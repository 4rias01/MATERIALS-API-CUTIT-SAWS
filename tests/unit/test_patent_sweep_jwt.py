"""Cliente de Patent Sweep: login JWT, caché y renovación del token (HU-09)."""

import asyncio
import json
import logging
import secrets

import httpx
import pytest

from app.core.exceptions import ErrorServicioExterno
from app.infraestructure.clients.patent_sweep_client import MARGEN_RENOVACION_S, PatentSweepClient
from app.infraestructure.interfaces.patent_sweep_client import SolicitudEvaluacion
from tests.conftest import configuracion_de_prueba

RUTA_LOGIN = "/api/v1/auth/login"
RUTA_EVALUACION = "/api/v1/patentes/evaluar-formula"
SOLICITUD: SolicitudEvaluacion = {
    "formulaId": "form-001",
    "ticketEvaluacionId": "tck-001",
    "nombre": "Mezcla",
    "aplicacionTecnica": "Corte",
    "componentes": [],
}


class Reloj:
    def __init__(self) -> None:
        self.ahora = 1000.0

    def __call__(self) -> float:
        return self.ahora


class PatentSweepFalso:
    """Simula Patent Sweep: emite tokens numerados y solo acepta los que siguen vigentes."""

    def __init__(self, expira_en: object = 3600, estado_login: int = 200) -> None:
        self.expira_en = expira_en
        self.estado_login = estado_login
        self.emitidos: list[str] = []
        self.revocados: set[str] = set()
        self.peticiones: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.peticiones.append(request)
        if request.url.path == RUTA_LOGIN:
            if self.estado_login != 200:
                return httpx.Response(self.estado_login, json={"status": self.estado_login, "detail": "Credenciales inválidas"})
            token = f"token-{len(self.emitidos) + 1}"
            self.emitidos.append(token)
            return httpx.Response(200, json={"accessToken": token, "tokenType": "Bearer", "expiresIn": self.expira_en})
        autorizacion = request.headers.get("Authorization", "")
        token = autorizacion.removeprefix("Bearer ")
        if token not in self.emitidos or token in self.revocados:
            return httpx.Response(401, json={"status": 401, "detail": "Debe iniciar sesión para continuar"})
        return httpx.Response(202, json={"mensaje": "Evaluación recibida y en proceso"})

    def logins(self) -> int:
        return sum(1 for p in self.peticiones if p.url.path == RUTA_LOGIN)


def _cliente(servidor: PatentSweepFalso, reloj: Reloj | None = None, clave: str | None = None) -> PatentSweepClient:
    config = configuracion_de_prueba(
        patent_sweep_url="https://patentes.prueba",
        patent_sweep_ruta_evaluacion=RUTA_EVALUACION,
        patent_sweep_usuario="servicio-materiales",
        patent_sweep_clave=clave or secrets.token_hex(12),
    )
    http = httpx.AsyncClient(transport=httpx.MockTransport(servidor))
    return PatentSweepClient(http, config, reloj=reloj or Reloj())


async def test_hace_login_y_envia_el_token_como_bearer() -> None:
    servidor = PatentSweepFalso()
    clave = secrets.token_hex(12)

    await _cliente(servidor, clave=clave).solicitar_evaluacion(SOLICITUD)

    login, evaluacion = servidor.peticiones
    assert login.method == "POST"
    assert json.loads(login.content) == {"username": "servicio-materiales", "password": clave}
    assert evaluacion.url.path == RUTA_EVALUACION
    assert evaluacion.headers["Authorization"] == "Bearer token-1"
    assert json.loads(evaluacion.content)["ticketEvaluacionId"] == "tck-001"


async def test_reutiliza_el_token_mientras_esta_vigente() -> None:
    servidor = PatentSweepFalso()
    cliente = _cliente(servidor)

    for _ in range(3):
        await cliente.solicitar_evaluacion(SOLICITUD)

    assert servidor.logins() == 1


async def test_renueva_el_token_antes_de_que_venza() -> None:
    servidor = PatentSweepFalso(expira_en=3600)
    reloj = Reloj()
    cliente = _cliente(servidor, reloj)
    await cliente.solicitar_evaluacion(SOLICITUD)

    reloj.ahora += 3600 - MARGEN_RENOVACION_S - 1
    await cliente.solicitar_evaluacion(SOLICITUD)
    assert servidor.logins() == 1

    reloj.ahora += 2
    await cliente.solicitar_evaluacion(SOLICITUD)
    assert servidor.logins() == 2
    assert servidor.peticiones[-1].headers["Authorization"] == "Bearer token-2"


async def test_si_rechazan_el_token_hace_login_y_reintenta_una_vez() -> None:
    servidor = PatentSweepFalso()
    cliente = _cliente(servidor)
    await cliente.solicitar_evaluacion(SOLICITUD)
    servidor.revocados.add("token-1")

    await cliente.solicitar_evaluacion(SOLICITUD)

    assert servidor.logins() == 2
    assert servidor.peticiones[-1].headers["Authorization"] == "Bearer token-2"


async def test_si_tambien_rechazan_el_token_nuevo_responde_falla_de_patent_sweep() -> None:
    servidor = PatentSweepFalso()
    servidor.revocados.update({"token-1", "token-2", "token-3"})

    with pytest.raises(ErrorServicioExterno) as error:
        await _cliente(servidor).solicitar_evaluacion(SOLICITUD)

    assert error.value.causa == ErrorServicioExterno.RESPUESTA_INESPERADA
    assert servidor.logins() == 2  # un solo reintento


@pytest.mark.parametrize("estado", [400, 401])
async def test_credenciales_rechazadas_en_el_login(estado: int) -> None:
    servidor = PatentSweepFalso(estado_login=estado)

    with pytest.raises(ErrorServicioExterno) as error:
        await _cliente(servidor).solicitar_evaluacion(SOLICITUD)

    assert error.value.estado_recibido == estado
    assert [p.url.path for p in servidor.peticiones] == [RUTA_LOGIN]


@pytest.mark.parametrize("cuerpo", [{}, {"accessToken": ""}, {"accessToken": 123}, ["no es un objeto"]])
async def test_login_sin_token_es_respuesta_inesperada(cuerpo: object) -> None:
    def servidor(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=cuerpo)

    config = configuracion_de_prueba(
        patent_sweep_url="https://patentes.prueba",
        patent_sweep_ruta_evaluacion=RUTA_EVALUACION,
        patent_sweep_usuario="servicio-materiales",
        patent_sweep_clave=secrets.token_hex(12),
    )
    cliente = PatentSweepClient(httpx.AsyncClient(transport=httpx.MockTransport(servidor)), config)

    with pytest.raises(ErrorServicioExterno):
        await cliente.solicitar_evaluacion(SOLICITUD)


@pytest.mark.parametrize("expira_en", [None, "3600", -5, 0, True])
async def test_vigencia_invalida_usa_la_vigencia_por_defecto(expira_en: object) -> None:
    servidor = PatentSweepFalso(expira_en=expira_en)
    reloj = Reloj()
    cliente = _cliente(servidor, reloj)
    await cliente.solicitar_evaluacion(SOLICITUD)

    reloj.ahora += 100  # menos que la vigencia por defecto (300 s) menos el margen
    await cliente.solicitar_evaluacion(SOLICITUD)

    assert servidor.logins() == 1


async def test_vigencia_corta_usa_la_mitad() -> None:
    servidor = PatentSweepFalso(expira_en=30)
    reloj = Reloj()
    cliente = _cliente(servidor, reloj)
    await cliente.solicitar_evaluacion(SOLICITUD)

    reloj.ahora += 14
    await cliente.solicitar_evaluacion(SOLICITUD)
    reloj.ahora += 2
    await cliente.solicitar_evaluacion(SOLICITUD)

    assert servidor.logins() == 2


async def test_peticiones_simultaneas_hacen_un_solo_login() -> None:
    servidor = PatentSweepFalso()
    cliente = _cliente(servidor)

    await asyncio.gather(*(cliente.solicitar_evaluacion(SOLICITUD) for _ in range(5)))

    assert servidor.logins() == 1


async def test_sin_usuario_configurado_llama_sin_token() -> None:
    servidor = PatentSweepFalso()
    config = configuracion_de_prueba(patent_sweep_url="https://patentes.prueba", patent_sweep_ruta_evaluacion=RUTA_EVALUACION)
    cliente = PatentSweepClient(httpx.AsyncClient(transport=httpx.MockTransport(servidor)), config)

    with pytest.raises(ErrorServicioExterno):  # el servidor falso exige token
        await cliente.solicitar_evaluacion(SOLICITUD)

    assert servidor.logins() == 0
    assert "Authorization" not in servidor.peticiones[0].headers


async def test_ni_el_token_ni_la_clave_van_al_log(caplog: pytest.LogCaptureFixture) -> None:
    clave = secrets.token_hex(12)
    servidor = PatentSweepFalso()
    servidor.revocados.update({"token-1", "token-2"})

    with caplog.at_level(logging.DEBUG), pytest.raises(ErrorServicioExterno):
        await _cliente(servidor, clave=clave).solicitar_evaluacion(SOLICITUD)

    registrado = " ".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)
    assert clave not in registrado
    assert "token-1" not in registrado
    assert "token-2" not in registrado


@pytest.mark.parametrize(
    "valores",
    [
        {"patent_sweep_usuario": "servicio-materiales"},
        {"patent_sweep_clave": "una-clave"},
        {"patent_sweep_usuario": "servicio-materiales", "patent_sweep_clave": "   "},
    ],
)
def test_usuario_y_clave_van_juntos(valores: dict[str, str]) -> None:
    with pytest.raises(ValueError, match="PATENT_SWEEP_USUARIO y PATENT_SWEEP_CLAVE"):
        configuracion_de_prueba(**valores)


def test_usuario_y_clave_vacios_equivalen_a_no_configurados() -> None:
    config = configuracion_de_prueba(patent_sweep_usuario="", patent_sweep_clave="")

    assert config.patent_sweep_usuario is None
    assert config.patent_sweep_clave is None
