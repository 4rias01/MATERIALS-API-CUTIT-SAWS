"""Criterios de aceptación de HU-07 a través de sus rutas HTTP."""

from typing import Any

import httpx
import pytest

from app.business.domain import mensajes
from app.business.domain.mensajes import formatear
from app.core.exceptions import ErrorBaseDatos
from tests.hu.test_hu05_registrar_formula import Escenario, _cuerpo
from tests.hu.test_hu05_registrar_formula import escenario as escenario

pytestmark = pytest.mark.hu
RUTA = "/formulas/form-001"


@pytest.fixture(autouse=True)
async def formula_registrada(cliente: httpx.AsyncClient, escenario: Escenario) -> dict[str, Any]:
    respuesta = await cliente.post("/formulas", json=_cuerpo())
    assert respuesta.status_code == 201, respuesta.json()
    return respuesta.json()


@pytest.mark.parametrize("estado", ["BORRADOR", "RECHAZADA_POR_INFRACCION"])
async def test_carga_edicion_y_actualiza_version(
    cliente: httpx.AsyncClient, escenario: Escenario, formula_registrada: dict[str, Any], estado: str,
) -> None:
    escenario.formulas.formulas["form-001"].estado = estado
    edicion = await cliente.get(f"{RUTA}/edicion")
    assert edicion.status_code == 200
    ficha = edicion.json()
    assert (ficha["formulaId"], ficha["nombre"], ficha["aplicacionTecnica"], ficha["estado"]) == (
        "form-001", formula_registrada["nombre"], formula_registrada["aplicacionTecnica"], estado,
    )
    assert [(c["materialId"], c["cantidad"], c["unidadMedida"]) for c in ficha["componentes"]] == [
        ("mat-001", 2.125, "kg"), ("mat-002", 3, "und"),
    ]

    cuerpo = _cuerpo(nombre="MEZCLA DE CORTE", aplicacionTecnica="Corte de acero 304")
    cuerpo["componentes"][0]["cantidad"] = 4.25
    cuerpo["componentes"].reverse()
    respuesta = await cliente.put(RUTA, json=cuerpo)
    assert respuesta.status_code == 200, respuesta.json()
    datos = respuesta.json()
    assert (datos["version"], datos["estado"], datos["mensaje"]) == (2, "BORRADOR", mensajes.HU07_EXITO)
    assert (datos["formulaId"], datos["fechaRegistro"]) == ("form-001", formula_registrada["fechaRegistro"])
    assert datos["fechaUltimaActualizacion"] > formula_registrada["fechaUltimaActualizacion"]
    assert datos["aplicacionTecnica"] == cuerpo["aplicacionTecnica"]
    assert datos["componentes"][0] == {"sku": "MP-00001", "nombre": "Acero", "cantidad": 4.25, "unidadMedida": "kg"}
    consulta = await cliente.get(RUTA)
    assert consulta.status_code == 200
    assert consulta.json() == {campo: valor for campo, valor in datos.items() if campo != "mensaje"}


@pytest.mark.parametrize(
    ("cambios", "mensaje"),
    [
        ({"nombre": ...}, mensajes.HU07_NOMBRE_OBLIGATORIO),
        ({"aplicacionTecnica": " "}, mensajes.HU07_APLICACION_OBLIGATORIA),
        ({"componentes": []}, mensajes.HU07_MINIMO_COMPONENTES),
        ({"nombre": "Mezcla 2"}, mensajes.HU07_FORMATO_NOMBRE),
        ({"nombre": "A" * 81}, mensajes.HU07_LONGITUD_NOMBRE),
        ({"aplicacionTecnica": "A" * 201}, mensajes.HU07_LONGITUD_APLICACION),
        ({"aplicacionTecnica": "Corte!"}, mensajes.SOLICITUD_INVALIDA),
        ({"codigo": "form-001"}, mensajes.HU07_SOLO_LECTURA),
        ({"version": 4}, mensajes.HU07_SOLO_LECTURA),
        (
            {"componentes": [{"materialId": "mat-001", "cantidad": 1}] * 2},
            formatear(mensajes.HU07_MATERIAL_REPETIDO, IDMaterial="mat-001"),
        ),
    ],
)
async def test_rechaza_entrada_invalida(
    cliente: httpx.AsyncClient, escenario: Escenario, cambios: dict[str, Any], mensaje: str,
) -> None:
    respuesta = await cliente.put(RUTA, json=_cuerpo(**cambios))
    assert (respuesta.status_code, respuesta.json()["mensaje"]) == (400, mensaje)
    assert escenario.formulas.formulas["form-001"].version == 1


@pytest.mark.parametrize(
    ("valor", "plantilla"),
    [
        (..., mensajes.HU07_CANTIDAD_INVALIDA),
        (None, mensajes.HU07_CANTIDAD_INVALIDA),
        (False, mensajes.HU07_CANTIDAD_INVALIDA),
        ("abc", mensajes.HU07_CANTIDAD_INVALIDA),
        (0, mensajes.HU07_CANTIDAD_INVALIDA),
        (-1, mensajes.HU07_CANTIDAD_INVALIDA),
        (1000000, mensajes.HU07_DIGITOS_CANTIDAD),
        ("0.0001", mensajes.HU07_DIGITOS_CANTIDAD),
    ],
)
async def test_valida_cantidad(cliente: httpx.AsyncClient, valor: Any, plantilla: str) -> None:
    cuerpo = _cuerpo()
    linea = cuerpo["componentes"][0]
    if valor is ...:
        del linea["cantidad"]
    else:
        linea["cantidad"] = valor
    respuesta = await cliente.put(RUTA, json=cuerpo)
    assert (respuesta.status_code, respuesta.json()["mensaje"]) == (400, formatear(plantilla, IDMaterial="mat-001"))


@pytest.mark.parametrize(
    ("cambio", "codigo", "mensaje"),
    [
        ({"unidadMedida": "kg"}, 400, mensajes.HU07_SOLO_LECTURA),
        ({"materialId": "mat-999"}, 422, mensajes.HU07_MATERIAL_NO_DISPONIBLE),
        ({"cantidad": 2.5}, 422, formatear(mensajes.HU07_CANTIDAD_ENTERA, NombreMaterial="Tornillo")),
    ],
)
async def test_valida_unidad_y_material(
    cliente: httpx.AsyncClient, cambio: dict[str, Any], codigo: int, mensaje: str,
) -> None:
    cuerpo = _cuerpo()
    cuerpo["componentes"][1].update(cambio)
    respuesta = await cliente.put(RUTA, json=cuerpo)
    assert (respuesta.status_code, respuesta.json()["mensaje"]) == (codigo, mensaje)


async def test_rechaza_material_inactivo(cliente: httpx.AsyncClient, escenario: Escenario) -> None:
    escenario.materiales.materiales["mat-001"].estado = "INACTIVO"
    respuesta = await cliente.put(RUTA, json=_cuerpo())
    assert (respuesta.status_code, respuesta.json()["mensaje"]) == (422, mensajes.HU07_MATERIAL_NO_DISPONIBLE)


@pytest.mark.parametrize("estado", ["EVALUANDO_PATENTE", "APROBADA", "DESCONTINUADA"])
async def test_estado_bloquea_carga_y_guardado(cliente: httpx.AsyncClient, escenario: Escenario, estado: str) -> None:
    escenario.formulas.formulas["form-001"].estado = estado
    consulta = await cliente.get(RUTA)
    assert consulta.status_code == 200
    assert consulta.json()["estado"] == estado
    for respuesta in (await cliente.get(f"{RUTA}/edicion"), await cliente.put(RUTA, json=_cuerpo())):
        assert (respuesta.status_code, respuesta.json()["mensaje"]) == (409, mensajes.HU07_ESTADO_INVALIDO)


@pytest.mark.parametrize("identificador", ["abc", "form-999"])
async def test_formula_no_encontrada(cliente: httpx.AsyncClient, identificador: str) -> None:
    ruta = f"/formulas/{identificador}"
    for respuesta in (await cliente.get(f"{ruta}/edicion"), await cliente.put(ruta, json=_cuerpo())):
        assert (respuesta.status_code, respuesta.json()["mensaje"]) == (404, mensajes.HU07_NO_ENCONTRADA)


async def test_nombre_duplicado_en_otra_formula(cliente: httpx.AsyncClient) -> None:
    assert (await cliente.post("/formulas", json=_cuerpo(nombre="Otra fórmula"))).status_code == 201
    nombre = "OTRA FÓRMULA"
    respuesta = await cliente.put(RUTA, json=_cuerpo(nombre=nombre))
    assert (respuesta.status_code, respuesta.json()["mensaje"]) == (
        409, formatear(mensajes.HU05_C6_1, NombreIngresado=nombre),
    )


async def test_fallo_en_guardado_revierte_y_registra_trace_id(
    cliente: httpx.AsyncClient, escenario: Escenario, caplog: pytest.LogCaptureFixture,
) -> None:
    escenario.uow.error_en_commit = ErrorBaseDatos("Se perdió la conexión")
    respuesta = await cliente.put(RUTA, json=_cuerpo(nombre="Otra fórmula"))
    assert (respuesta.status_code, respuesta.json()["mensaje"]) == (500, mensajes.HU07_ERROR_BD)
    assert escenario.uow.confirmaciones == 1 and escenario.uow.reversiones >= 1
    trace_id = respuesta.json()["traceId"]
    assert trace_id == respuesta.headers["X-Trace-Id"]
    assert any(getattr(registro, "trace_id", None) == trace_id for registro in caplog.records)
