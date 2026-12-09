"""HU-10: contrato, trámite activo, persistencia y errores del dictamen legal."""

import logging
from copy import deepcopy
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI

from app.api.dependencies import obtener_formula_service
from app.business.domain import mensajes
from app.core.exceptions import ErrorBaseDatos
from tests.hu.test_hu05_registrar_formula import VALIDO, Escenario

pytestmark = pytest.mark.hu
RUTA = "/formulas/form-001/dictamen-patente"
PATENTE = {"conflictoId": "001234", "titulo": "Método de corte 123"}
DICTAMEN = {"ticketEvaluacionId": "tck-001", "resultado": "SIN_INFRACCION", "patentesEnConflicto": []}


@pytest.fixture
async def datos(app: FastAPI, cliente: httpx.AsyncClient) -> Escenario:
    escenario = Escenario()
    app.dependency_overrides[obtener_formula_service] = escenario.servicio
    assert (await cliente.post("/formulas", json=VALIDO)).status_code == 201
    formula = escenario.formulas.formulas["form-001"]
    formula.estado = "EVALUANDO_PATENTE"
    formula.ticket_evaluacion_id = "tck-001"
    return escenario


async def test_dictamen_sin_infraccion_publica_la_composicion_para_patent_sweep(
    cliente: httpx.AsyncClient, datos: Escenario
) -> None:
    ruta = "/formulas/aprobadas"
    assert (await cliente.get(ruta)).json()["formulas"] == []
    assert (await cliente.post(RUTA, json=DICTAMEN)).status_code == 200
    listado = await cliente.get(ruta)
    assert listado.status_code == 200
    assert listado.json()["totalRegistros"] == 1
    formula, = listado.json()["formulas"]
    assert (formula["formulaId"], formula["estado"]) == ("form-001", "APROBADA")
    assert [c["materialId"] for c in formula["componentes"]] == [c["materialId"] for c in VALIDO["componentes"]]


@pytest.mark.parametrize("infraccion", [False, True])
async def test_c1_c2_registra_dictamen_completo_y_auditoria(cliente: httpx.AsyncClient, datos: Escenario, infraccion: bool) -> None:
    cuerpo = {**DICTAMEN, "resultado": "INFRACCION", "patentesEnConflicto": [PATENTE]} if infraccion else DICTAMEN
    formula = datos.formulas.formulas["form-001"]
    fecha = formula.fecha_actualizacion
    respuesta = await cliente.post(RUTA, json=cuerpo)
    estado = "RECHAZADA_POR_INFRACCION" if infraccion else "APROBADA"
    assert respuesta.status_code == 200
    assert respuesta.json() == {
        "formulaId": "form-001",
        "ticketEvaluacionId": "tck-001",
        "estado": estado,
        "mensaje": mensajes.HU10_C2 if infraccion else mensajes.HU10_C1,
    }
    assert formula.estado == estado
    assert formula.dictamen_legal == cuerpo
    assert formula.fecha_actualizacion > fecha
    assert formula.version == 1
    registro = datos.auditoria.registros[-1]
    assert (registro.operacion, registro.resultado_http, registro.recurso_id) == ("REGISTRAR_DICTAMEN_PATENTE", 200, "form-001")
    assert registro.detalle == cuerpo
    assert registro.trace_id == respuesta.headers["X-Trace-Id"]


@pytest.mark.parametrize(
    "cambios,mensaje",
    [
        ({"ticketEvaluacionId": ...}, mensajes.HU10_C4_1),
        ({"ticketEvaluacionId": None}, mensajes.HU10_C4_1),
        ({"ticketEvaluacionId": ""}, mensajes.HU10_C4_1),
        ({"ticketEvaluacionId": "   "}, mensajes.HU10_C4_1),
        ({"ticketEvaluacionId": "tck-01"}, mensajes.HU10_TICKET_INVALIDO),
        ({"ticketEvaluacionId": 123}, mensajes.HU10_TICKET_INVALIDO),
        ({"resultado": ...}, mensajes.HU10_C4_2),
        ({"resultado": None}, mensajes.HU10_C4_2),
        ({"resultado": ""}, mensajes.HU10_C4_2),
        ({"resultado": "APROBADA"}, mensajes.HU10_C4_2),
        ({"resultado": "sin_infraccion"}, mensajes.HU10_C4_2),
        ({"resultado": "INFRACCION"}, mensajes.HU10_C4_3),
        ({"patentesEnConflicto": [PATENTE]}, mensajes.HU10_C4_4),
        ({"patentesEnConflicto": ...}, mensajes.HU10_C4_7),
        ({"patentesEnConflicto": None}, mensajes.HU10_C4_7),
        ({"patentesEnConflicto": {}}, mensajes.HU10_C4_7),
        ({"patentesEnConflicto": "[]"}, mensajes.HU10_C4_7),
        ({"resultado": "INFRACCION", "patentesEnConflicto": [PATENTE] * 51}, mensajes.HU10_C4_6),
    ],
)
async def test_c3_c4_rechaza_datos_invalidos_antes_de_consultar_bd(
    cliente: httpx.AsyncClient, datos: Escenario, monkeypatch: pytest.MonkeyPatch, cambios: dict[str, Any], mensaje: str
) -> None:
    buscar = AsyncMock()
    monkeypatch.setattr(datos.formulas, "obtener_para_actualizar", buscar)
    cuerpo = {k: v for k, v in {**DICTAMEN, **cambios}.items() if v is not ...}
    respuesta = await cliente.post(RUTA, json=cuerpo)
    assert (respuesta.status_code, respuesta.json()["mensaje"]) == (400, mensaje)
    buscar.assert_not_awaited()
    assert datos.formulas.formulas["form-001"].estado == "EVALUANDO_PATENTE"


@pytest.mark.parametrize(
    "patente",
    [
        None,
        {},
        "001234",
        {"conflictoId": "001234"},
        {"titulo": "Patente"},
        {**PATENTE, "conflictoId": 123456},
        {**PATENTE, "conflictoId": "12345"},
        {**PATENTE, "conflictoId": "1234567"},
        {**PATENTE, "conflictoId": "\uff11\uff12\uff13\uff14\uff15\uff16"},
        {**PATENTE, "titulo": ""},
        {**PATENTE, "titulo": " "},
        {**PATENTE, "titulo": "A" * 61},
        {**PATENTE, "titulo": 123},
        {**PATENTE, "titulo": "Corte!"},
    ],
)
async def test_c3_c4_5_valida_cada_patente(cliente: httpx.AsyncClient, datos: Escenario, patente: Any) -> None:
    respuesta = await cliente.post(RUTA, json={**DICTAMEN, "resultado": "INFRACCION", "patentesEnConflicto": [patente]})
    assert (respuesta.status_code, respuesta.json()["mensaje"]) == (400, mensajes.HU10_C4_5)
    assert datos.formulas.formulas["form-001"].dictamen_legal is None


async def test_c3_acepta_limites_y_conserva_ceros(cliente: httpx.AsyncClient, datos: Escenario) -> None:
    patentes = [{"conflictoId": f"{i:06d}", "titulo": "A" * 60} for i in range(50)]
    respuesta = await cliente.post(RUTA, json={**DICTAMEN, "resultado": "INFRACCION", "patentesEnConflicto": patentes})
    assert respuesta.status_code == 200
    assert datos.formulas.formulas["form-001"].dictamen_legal["patentesEnConflicto"] == patentes


@pytest.mark.parametrize("identificador", ["form-999", "incorrecto", "form-01", "form-1234567"])
async def test_c5_formula_no_encontrada(cliente: httpx.AsyncClient, datos: Escenario, identificador: str) -> None:
    respuesta = await cliente.post(f"/formulas/{identificador}/dictamen-patente", json=DICTAMEN)
    assert (respuesta.status_code, respuesta.json()["mensaje"]) == (
        404,
        f"La fórmula con ID '{identificador}' no fue encontrada en el sistema",
    )


@pytest.mark.parametrize("estado", ["BORRADOR", "APROBADA", "RECHAZADA_POR_INFRACCION", "DESCONTINUADA"])
async def test_c6_1_rechaza_estado_distinto_de_evaluando(cliente: httpx.AsyncClient, datos: Escenario, estado: str) -> None:
    formula = datos.formulas.formulas["form-001"]
    formula.estado = estado
    respuesta = await cliente.post(RUTA, json=DICTAMEN)
    assert (respuesta.status_code, respuesta.json()["mensaje"]) == (409, mensajes.HU10_C6_1)
    assert formula.estado == estado and formula.dictamen_legal is None


async def test_c6_2_ticket_ajeno_y_reintento_no_sobrescriben_dictamen(cliente: httpx.AsyncClient, datos: Escenario) -> None:
    respuesta = await cliente.post(RUTA, json={**DICTAMEN, "ticketEvaluacionId": "tck-002"})
    assert (respuesta.status_code, respuesta.json()["mensaje"]) == (409, mensajes.HU10_C6_2)
    assert datos.formulas.formulas["form-001"].dictamen_legal is None
    assert (await cliente.post(RUTA, json=DICTAMEN)).status_code == 200
    original = deepcopy(datos.formulas.formulas["form-001"].dictamen_legal)
    assert (await cliente.post(RUTA, json={**DICTAMEN, "resultado": "INFRACCION", "patentesEnConflicto": [PATENTE]})).status_code == 409
    assert datos.formulas.formulas["form-001"].dictamen_legal == original


@pytest.mark.parametrize("al_confirmar", [False, True])
async def test_c7_fallo_bd_revierte_y_registra_trace_id(
    cliente: httpx.AsyncClient, datos: Escenario, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, al_confirmar: bool
) -> None:
    if al_confirmar:
        datos.uow.fallar_en_commit = True
    else:
        monkeypatch.setattr(datos.formulas, "obtener_para_actualizar", AsyncMock(side_effect=ErrorBaseDatos("timeout")))
    with caplog.at_level(logging.ERROR, logger="app.errores"):
        respuesta = await cliente.post(RUTA, json=DICTAMEN)
    assert (respuesta.status_code, respuesta.json()["mensaje"]) == (500, mensajes.HU10_C7)
    assert datos.uow.reversiones == 1
    assert respuesta.json()["traceId"] == respuesta.headers["X-Trace-Id"]
    assert any(getattr(r, "trace_id", None) == respuesta.json()["traceId"] for r in caplog.records)


# Dictamen sin ticket del barrido automático de Patent Sweep (acordado con ellos el 2026-12-08).
BARRIDO = {
    "resultado": "INFRACCION",
    "patentesEnConflicto": [{"conflictoId": "100001", "titulo": "Aleación de hierro"}],
    "origen": "BARRIDO_AUTOMATICO",
    "mensaje": "Conflicto de patente detectado por barrido automático; requiere nueva revisión.",
}


@pytest.mark.parametrize("ticket", [{}, {"ticketEvaluacionId": None}])
async def test_barrido_sin_ticket_rechaza_una_formula_aprobada(
    cliente: httpx.AsyncClient, datos: Escenario, ticket: dict[str, Any]
) -> None:
    formula = datos.formulas.formulas["form-001"]
    formula.estado = "APROBADA"
    respuesta = await cliente.post(RUTA, json={**BARRIDO, **ticket})
    assert respuesta.status_code == 200
    assert respuesta.json() == {
        "formulaId": "form-001",
        "ticketEvaluacionId": None,
        "estado": "RECHAZADA_POR_INFRACCION",
        "mensaje": mensajes.HU10_C2,
    }
    assert formula.estado == "RECHAZADA_POR_INFRACCION"
    assert formula.ticket_evaluacion_id == "tck-001"
    assert formula.dictamen_legal == {"ticketEvaluacionId": None, **BARRIDO}
    registro = datos.auditoria.registros[-1]
    assert (registro.operacion, registro.resultado_http, registro.detalle) == ("REGISTRAR_DICTAMEN_PATENTE", 200, formula.dictamen_legal)
    ficha = (await cliente.get("/formulas/form-001")).json()
    assert ficha["patentesEnConflicto"] == BARRIDO["patentesEnConflicto"]
    assert (await cliente.get("/formulas/aprobadas")).json()["formulas"] == []


async def test_barrido_sobre_formula_rechazada_suma_patentes_sin_duplicar(cliente: httpx.AsyncClient, datos: Escenario) -> None:
    formula = datos.formulas.formulas["form-001"]
    formula.estado = "APROBADA"
    assert (await cliente.post(RUTA, json=BARRIDO)).status_code == 200
    otra = {"conflictoId": "100002", "titulo": "Aleación de cobalto"}
    respuesta = await cliente.post(RUTA, json={**BARRIDO, "patentesEnConflicto": [*BARRIDO["patentesEnConflicto"], otra]})
    assert (respuesta.status_code, respuesta.json()["estado"]) == (200, "RECHAZADA_POR_INFRACCION")
    assert formula.dictamen_legal["patentesEnConflicto"] == [*BARRIDO["patentesEnConflicto"], otra]
    assert (await cliente.post(RUTA, json=BARRIDO)).status_code == 200
    assert len(formula.dictamen_legal["patentesEnConflicto"]) == 2


@pytest.mark.parametrize("estado", ["BORRADOR", "EVALUANDO_PATENTE", "DESCONTINUADA"])
async def test_barrido_rechaza_estados_distintos_de_aprobada(cliente: httpx.AsyncClient, datos: Escenario, estado: str) -> None:
    formula = datos.formulas.formulas["form-001"]
    formula.estado = estado
    respuesta = await cliente.post(RUTA, json=BARRIDO)
    assert (respuesta.status_code, respuesta.json()["mensaje"]) == (409, mensajes.HU10_BARRIDO_ESTADO)
    assert formula.estado == estado and formula.dictamen_legal is None


async def test_barrido_no_puede_aprobar_sin_ticket(cliente: httpx.AsyncClient, datos: Escenario) -> None:
    datos.formulas.formulas["form-001"].estado = "APROBADA"
    respuesta = await cliente.post(RUTA, json={**BARRIDO, "resultado": "SIN_INFRACCION", "patentesEnConflicto": []})
    assert (respuesta.status_code, respuesta.json()["mensaje"]) == (400, mensajes.HU10_C4_1)


async def test_dictamen_con_ticket_acepta_origen_y_mensaje(cliente: httpx.AsyncClient, datos: Escenario) -> None:
    cuerpo = {**DICTAMEN, "origen": "EVALUACION", "mensaje": "Sin hallazgos"}
    respuesta = await cliente.post(RUTA, json=cuerpo)
    assert (respuesta.status_code, respuesta.json()["estado"]) == (200, "APROBADA")
    assert datos.formulas.formulas["form-001"].dictamen_legal == cuerpo
