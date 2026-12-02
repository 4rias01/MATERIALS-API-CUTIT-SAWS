"""TT-01: autenticación entre servicios con API key.

Llamadas entrantes (401, 403, permisos por consumidor, rutas libres, modo de transición y
origen en la auditoría), validación de la configuración al arrancar y cabeceras salientes
hacia Inventario y Patent Sweep.
"""

import json
import secrets
from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI

from app.api import dependencies
from app.api.seguridad import tiene_permiso
from app.business.domain import mensajes
from app.core.api_keys import ConfiguracionApiKeysError, Consumidor, RegistroApiKeys
from app.core.config import Configuracion
from app.infraestructure.clients.circuit_breaker import CircuitBreaker
from app.infraestructure.clients.inventario_client import InventarioClient
from app.infraestructure.clients.patent_sweep_client import PatentSweepClient
from app.main import crear_app
from tests.conftest import CLAVES_PRUEBA, configuracion_de_prueba
from tests.dobles import AuditoriaRepositoryFalso, InventarioClientFalso, MaterialRepositoryFalso, UnitOfWorkFalsa
from tests.fabricas import un_material

CLAVE = {
    Consumidor.MATERIALES: CLAVES_PRUEBA["api_key_materiales"],
    Consumidor.PATENT_SWEEP: CLAVES_PRUEBA["api_key_patent_sweep"],
    Consumidor.FABRICACION: CLAVES_PRUEBA["api_key_fabricacion"],
}
NO_AUTORIZADO = (401, 403)


async def _cliente_sin_clave(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), base_url="http://pruebas") as c:
        yield c


@pytest.fixture
async def anonimo(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    """Cliente que no envía API key (el fixture ``cliente`` envía la de los operarios)."""
    async for c in _cliente_sin_clave(app):
        yield c


@pytest.fixture
async def app_registrar() -> AsyncIterator[FastAPI]:
    aplicacion = crear_app(configuracion_de_prueba(api_key_modo="registrar"))
    async with aplicacion.router.lifespan_context(aplicacion):
        yield aplicacion


def _con(consumidor: Consumidor) -> dict[str, str]:
    return {"X-API-Key": CLAVE[consumidor]}


# --- 401: sin clave o con clave no válida ---------------------------------------------------


@pytest.mark.parametrize(
    "metodo, ruta",
    [
        ("GET", "/materiales"),
        ("GET", "/materiales/mat-001"),
        ("POST", "/materiales"),
        ("PUT", "/materiales/mat-001"),
        ("DELETE", "/materiales/mat-001"),
        ("GET", "/formulas"),
        ("GET", "/formulas/aprobadas"),
        ("POST", "/formulas/form-001/dictamen-patente"),
    ],
)
async def test_sin_api_key_responde_401(anonimo: httpx.AsyncClient, metodo: str, ruta: str) -> None:
    r = await anonimo.request(metodo, ruta)

    assert (r.status_code, r.json()["mensaje"]) == (401, mensajes.TT01_SIN_API_KEY)
    assert r.json()["traceId"] == r.headers["X-Trace-Id"]


async def test_cabecera_vacia_responde_401(anonimo: httpx.AsyncClient) -> None:
    r = await anonimo.get("/materiales", headers={"X-API-Key": "   "})
    assert (r.status_code, r.json()["mensaje"]) == (401, mensajes.TT01_SIN_API_KEY)


async def test_la_clave_se_valida_antes_que_el_cuerpo(anonimo: httpx.AsyncClient) -> None:
    # Sin clave, un cuerpo inválido no llega a validarse: no se revela el contrato.
    r = await anonimo.post("/materiales", json={"nombre": ""})
    assert r.status_code == 401


async def test_api_key_no_valida_responde_401_y_no_queda_en_el_log(anonimo: httpx.AsyncClient, caplog: pytest.LogCaptureFixture) -> None:
    falsa = secrets.token_hex(24)

    r = await anonimo.get("/materiales", headers={"X-API-Key": falsa})

    assert (r.status_code, r.json()["mensaje"]) == (401, mensajes.TT01_API_KEY_INVALIDA)
    rechazo = [registro for registro in caplog.records if registro.getMessage() == "Petición rechazada: API key no válida"]
    assert rechazo
    assert (rechazo[0].metodo, rechazo[0].ruta) == ("GET", "/materiales")  # type: ignore[attr-defined]
    assert falsa not in caplog.text


async def test_una_clave_parecida_no_sirve(anonimo: httpx.AsyncClient) -> None:
    clave = CLAVE[Consumidor.MATERIALES]
    for parecida in (clave[:-1], clave + "0", clave.upper()):
        assert (await anonimo.get("/materiales", headers={"X-API-Key": parecida})).status_code == 401


# --- Rutas libres -------------------------------------------------------------------------


@pytest.mark.parametrize("ruta", ["/health", "/metrics", "/openapi.json", "/docs"])
async def test_rutas_libres_no_exigen_api_key(anonimo: httpx.AsyncClient, ruta: str) -> None:
    assert (await anonimo.get(ruta)).status_code not in NO_AUTORIZADO


async def test_una_ruta_inexistente_sigue_respondiendo_404(anonimo: httpx.AsyncClient) -> None:
    assert (await anonimo.get("/no-existe")).status_code == 404


# --- 403: permisos por consumidor ---------------------------------------------------------


@pytest.mark.parametrize(
    "consumidor, metodo, ruta",
    [
        (Consumidor.PATENT_SWEEP, "GET", "/formulas/aprobadas"),
        (Consumidor.PATENT_SWEEP, "GET", "/formulas/form-001"),
        (Consumidor.PATENT_SWEEP, "POST", "/formulas/form-001/dictamen-patente"),
        (Consumidor.FABRICACION, "GET", "/materiales"),
        (Consumidor.FABRICACION, "GET", "/materiales/mat-001"),
        (Consumidor.FABRICACION, "GET", "/formulas"),
        (Consumidor.FABRICACION, "GET", "/formulas/form-001"),
        (Consumidor.FABRICACION, "GET", "/formulas/aprobadas"),
        (Consumidor.MATERIALES, "DELETE", "/materiales/mat-001"),
        (Consumidor.MATERIALES, "POST", "/formulas/form-001/dictamen-patente"),
    ],
)
async def test_consumidor_con_permiso_pasa(anonimo: httpx.AsyncClient, consumidor: Consumidor, metodo: str, ruta: str) -> None:
    # Sin base de datos la operación falla después (500), pero la autenticación la deja pasar.
    r = await anonimo.request(metodo, ruta, headers=_con(consumidor), json={} if metodo in ("POST", "PUT") else None)
    assert r.status_code not in NO_AUTORIZADO


@pytest.mark.parametrize(
    "consumidor, metodo, ruta",
    [
        (Consumidor.PATENT_SWEEP, "GET", "/materiales"),
        (Consumidor.PATENT_SWEEP, "GET", "/formulas"),
        (Consumidor.PATENT_SWEEP, "POST", "/formulas"),
        (Consumidor.PATENT_SWEEP, "GET", "/formulas/form-001/edicion"),
        (Consumidor.PATENT_SWEEP, "GET", "/materiales/mat-001"),
        (Consumidor.PATENT_SWEEP, "PUT", "/formulas/form-001"),
        (Consumidor.FABRICACION, "POST", "/formulas"),
        (Consumidor.FABRICACION, "DELETE", "/materiales/mat-001"),
        (Consumidor.FABRICACION, "PATCH", "/formulas/form-001/descontinuar"),
        (Consumidor.FABRICACION, "POST", "/formulas/form-001/dictamen-patente"),
    ],
)
async def test_consumidor_sin_permiso_responde_403(anonimo: httpx.AsyncClient, consumidor: Consumidor, metodo: str, ruta: str) -> None:
    r = await anonimo.request(metodo, ruta, headers=_con(consumidor))

    assert r.status_code == 403
    assert r.json()["mensaje"] == f"El consumidor '{consumidor.value}' no tiene permiso para usar el servicio '{metodo} {ruta}'."


def test_solo_hay_consumidores_con_comunicacion_acordada() -> None:
    # Operarios, Patent Sweep y Fabricación. Notificaciones e Inventario no nos llaman.
    assert {c.value for c in Consumidor} == {"materiales-formulas", "patent-sweep", "fabricacion"}
    assert not tiene_permiso(Consumidor.PATENT_SWEEP, "DELETE", "/materiales/{id_material}")
    assert tiene_permiso(Consumidor.FABRICACION, "GET", "/formulas/{id}")


# --- Origen en la auditoría -----------------------------------------------------------------


async def test_el_consumidor_de_la_clave_queda_como_origen_en_la_auditoria(app: FastAPI, anonimo: httpx.AsyncClient) -> None:
    auditoria = AuditoriaRepositoryFalso()
    repo = MaterialRepositoryFalso([un_material(1)])
    app.dependency_overrides[dependencies.obtener_repositorio_materiales] = lambda: repo
    app.dependency_overrides[dependencies.obtener_unidad_de_trabajo] = lambda: UnitOfWorkFalsa()
    app.dependency_overrides[dependencies.obtener_repositorio_auditoria] = lambda: auditoria
    app.dependency_overrides[dependencies.obtener_cliente_inventario] = lambda: InventarioClientFalso()

    # X-Servicio-Origen se puede falsificar: con API key válida se ignora.
    cabeceras = {**_con(Consumidor.MATERIALES), "X-Servicio-Origen": "patent-sweep"}
    r = await anonimo.delete("/materiales/mat-001", headers=cabeceras)

    assert r.status_code == 200
    assert [a.origen for a in auditoria.registros] == ["materiales-formulas"]


# --- Modo de transición "registrar" ---------------------------------------------------------


async def test_modo_registrar_atiende_sin_clave_y_lo_registra(app_registrar: FastAPI, caplog: pytest.LogCaptureFixture) -> None:
    async for anonimo in _cliente_sin_clave(app_registrar):
        r = await anonimo.get("/materiales")

    assert r.status_code not in NO_AUTORIZADO
    assert "Petición sin API key atendida (modo registrar)" in caplog.text


async def test_modo_registrar_rechaza_claves_invalidas_y_aplica_permisos(app_registrar: FastAPI) -> None:
    async for anonimo in _cliente_sin_clave(app_registrar):
        assert (await anonimo.get("/materiales", headers={"X-API-Key": secrets.token_hex(24)})).status_code == 401
        assert (await anonimo.get("/materiales", headers=_con(Consumidor.PATENT_SWEEP))).status_code == 403


# --- Configuración al arrancar (falla cerrada) ----------------------------------------------


def test_modo_exigir_no_arranca_si_falta_una_clave() -> None:
    config = configuracion_de_prueba(api_key_fabricacion=None)

    with pytest.raises(ConfiguracionApiKeysError, match="API_KEY_FABRICACION no está definida"):
        crear_app(config)


@pytest.mark.parametrize("clave", ["corta", "a" * 65, "con espacio " + "a" * 30, "ñ" * 40])
def test_clave_con_formato_no_valido_impide_arrancar_sin_mostrarla(clave: str) -> None:
    with pytest.raises(ConfiguracionApiKeysError) as error:
        RegistroApiKeys.desde_configuracion(configuracion_de_prueba(api_key_fabricacion=clave))

    assert "API_KEY_FABRICACION debe tener entre 32 y 64 caracteres" in str(error.value)
    assert clave not in str(error.value)


def test_la_misma_clave_en_dos_consumidores_impide_arrancar() -> None:
    repetida = CLAVES_PRUEBA["api_key_materiales"]

    with pytest.raises(ConfiguracionApiKeysError, match="API_KEY_MATERIALES y API_KEY_FABRICACION tienen la misma clave") as error:
        RegistroApiKeys.desde_configuracion(configuracion_de_prueba(api_key_fabricacion=repetida))

    assert repetida not in str(error.value)


def test_modo_registrar_admite_claves_faltantes() -> None:
    registro = RegistroApiKeys.desde_configuracion(
        configuracion_de_prueba(api_key_modo="registrar", api_key_fabricacion=None)
    )
    assert registro.consumidores == (Consumidor.MATERIALES, Consumidor.PATENT_SWEEP)


def test_identifica_al_consumidor_y_no_expone_las_claves() -> None:
    registro = RegistroApiKeys.desde_configuracion(configuracion_de_prueba())

    assert {registro.identificar(CLAVE[c]) for c in Consumidor} == set(Consumidor)
    assert registro.identificar(secrets.token_hex(24)) is None
    assert all(clave not in repr(registro) for clave in CLAVE.values())


def test_un_valor_invalido_en_la_configuracion_no_aparece_en_el_error() -> None:
    with pytest.raises(ValueError) as error:
        Configuracion(_env_file=None, api_key_modo="secreto-que-no-debe-verse")  # type: ignore[call-arg, arg-type]
    assert "secreto-que-no-debe-verse" not in str(error.value)


# --- OpenAPI ----------------------------------------------------------------------------------


async def test_swagger_publica_el_esquema_de_api_key(app: FastAPI) -> None:
    esquema = app.openapi()

    assert esquema["components"]["securitySchemes"]["ApiKey"] == {
        "type": "apiKey",
        "in": "header",
        "name": "X-API-Key",
        "description": "API key asignada a cada célula consumidora.",
    }
    assert esquema["paths"]["/materiales"]["post"]["security"] == [{"ApiKey": []}]
    assert "security" not in esquema["paths"]["/health"]["get"]


# --- Llamadas salientes ----------------------------------------------------------------------


async def _cabeceras_enviadas(config: Configuracion, servicio: str) -> httpx.Headers:
    enviadas: list[httpx.Request] = []

    def recibir(request: httpx.Request) -> httpx.Response:
        enviadas.append(request)
        if servicio == "inventario":
            return httpx.Response(201, json={"articulo": {"codigo": "MP-00001"}})
        return httpx.Response(202)

    async with httpx.AsyncClient(transport=httpx.MockTransport(recibir)) as http:
        if servicio == "inventario":
            await InventarioClient(http, config, CircuitBreaker("inventario", 5, 30)).registrar_materia_prima("Acero", "kg")
        else:
            solicitud = {"formulaId": "form-001", "ticketEvaluacionId": "tck-001", "nombre": "Mezcla", "aplicacionTecnica": "Corte", "componentes": []}
            await PatentSweepClient(http, config).solicitar_evaluacion(solicitud)  # type: ignore[arg-type]
    return enviadas[0].headers


@pytest.mark.parametrize("servicio", ["inventario", "patent-sweep"])
async def test_envia_la_api_key_de_cada_celula_en_su_cabecera(servicio: str) -> None:
    clave = secrets.token_hex(24)
    prefijo = "inventario" if servicio == "inventario" else "patent_sweep"
    config = configuracion_de_prueba(
        patent_sweep_url="http://patentes.prueba",
        patent_sweep_ruta_evaluacion="/evaluaciones",
        **{f"{prefijo}_api_key": clave, f"{prefijo}_api_key_cabecera": "X-Clave-Celula"},
    )

    cabeceras = await _cabeceras_enviadas(config, servicio)

    assert cabeceras["X-Clave-Celula"] == clave
    assert cabeceras["X-Trace-Id"]


@pytest.mark.parametrize("servicio", ["inventario", "patent-sweep"])
async def test_sin_api_key_configurada_llama_sin_cabecera(servicio: str) -> None:
    config = configuracion_de_prueba(patent_sweep_url="http://patentes.prueba", patent_sweep_ruta_evaluacion="/evaluaciones")

    cabeceras = await _cabeceras_enviadas(config, servicio)

    assert "X-API-Key" not in cabeceras


def test_la_cabecera_saliente_debe_ser_un_nombre_http_valido() -> None:
    with pytest.raises(ValueError):
        configuracion_de_prueba(inventario_api_key_cabecera="X Api Key")


def test_los_mensajes_no_cambian_de_contrato() -> None:
    # Los mensajes 401/403 son los que se comunican a las otras células.
    assert json.dumps(mensajes.TT01_SIN_API_KEY, ensure_ascii=False).count("X-API-Key") == 1
    assert mensajes.marcadores(mensajes.TT01_SIN_PERMISO) == ["NombreConsumidor", "Metodo", "Ruta"]
