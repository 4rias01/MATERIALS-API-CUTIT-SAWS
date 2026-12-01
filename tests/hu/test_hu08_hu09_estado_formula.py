"""Pruebas de aceptación para las transiciones de la HU-08 y la HU-09."""

import json
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI

from app.api.dependencies import obtener_cliente_patent_sweep, obtener_formula_service
from app.core.exceptions import ErrorBaseDatos, ErrorServicioExterno
from app.infraestructure.clients.patent_sweep_client import PatentSweepClient
from tests.conftest import configuracion_de_prueba
from tests.hu.test_hu05_registrar_formula import VALIDO, Escenario

pytestmark = pytest.mark.hu
FORMULA = "/formulas/form-001"


@pytest.fixture
async def datos(app: FastAPI, cliente: httpx.AsyncClient) -> Escenario:
    escenario = Escenario()
    app.dependency_overrides[obtener_formula_service] = escenario.servicio
    assert (await cliente.post("/formulas", json=VALIDO)).status_code == 201
    return escenario


@pytest.fixture
def patentes(app: FastAPI) -> AsyncMock:
    externo = AsyncMock()
    app.dependency_overrides[obtener_cliente_patent_sweep] = lambda: externo
    return externo


@pytest.mark.parametrize("estado", ["BORRADOR", "APROBADA", "RECHAZADA_POR_INFRACCION"])
async def test_descontinuar_actualiza_estado_y_fecha(cliente: httpx.AsyncClient, datos: Escenario, estado: str) -> None:
    formula = datos.formulas.formulas["form-001"]
    formula.estado = estado
    anterior = formula.fecha_actualizacion

    respuesta = await cliente.patch(f"{FORMULA}/descontinuar")

    assert respuesta.status_code == 200
    assert respuesta.json() == {
        "formulaId": "form-001",
        "estado": "DESCONTINUADA",
        "mensaje": "Fórmula descontinuada exitosamente.",
    }
    assert formula.fecha_actualizacion > anterior
    assert (await cliente.patch(f"{FORMULA}/descontinuar")).status_code == 409


async def test_descontinuar_rechaza_parametros_y_distingue_id_inexistente(cliente: httpx.AsyncClient, datos: Escenario) -> None:
    assert (await cliente.patch(f"{FORMULA}/descontinuar?estado=APROBADA")).status_code == 400
    assert (await cliente.request("PATCH", f"{FORMULA}/descontinuar", json={})).status_code == 400
    assert (await cliente.patch("/formulas/incorrecto/descontinuar")).status_code == 400
    assert (await cliente.patch("/formulas/form-999/descontinuar")).status_code == 404
    assert datos.formulas.formulas["form-001"].estado == "BORRADOR"


async def test_evaluar_envia_composicion_y_asigna_ticket(cliente: httpx.AsyncClient, datos: Escenario, patentes: AsyncMock) -> None:
    respuesta = await cliente.post(f"{FORMULA}/evaluacion-patente")
    assert respuesta.status_code == 202
    assert respuesta.json() == {
        "formulaId": "form-001",
        "ticketEvaluacionId": "tck-001",
        "estado": "EVALUANDO_PATENTE",
        "mensaje": "Solicitud enviada al departamento de patentes exitosamente. Ticket asignado: tck-001",
    }
    patentes.solicitar_evaluacion.assert_awaited_once()
    solicitud = patentes.solicitar_evaluacion.await_args.args[0]
    assert solicitud["ticketEvaluacionId"] == "tck-001"
    assert [c["unidadMedida"] for c in solicitud["componentes"]] == ["kg", "und"]
    assert datos.formulas.formulas["form-001"].ticket_evaluacion_id == "tck-001"
    assert (await cliente.post(f"{FORMULA}/evaluacion-patente")).status_code == 409
    assert (await cliente.patch(f"{FORMULA}/descontinuar")).status_code == 409
    patentes.solicitar_evaluacion.assert_awaited_once()


async def test_evaluar_material_inactivo_o_id_invalido_no_invoca_patentes(
    cliente: httpx.AsyncClient, datos: Escenario, patentes: AsyncMock
) -> None:
    datos.formulas.formulas["form-001"].componentes[0].material.estado = "INACTIVO"
    assert (await cliente.post(f"{FORMULA}/evaluacion-patente")).status_code == 422
    assert (await cliente.post("/formulas/incorrecto/evaluacion-patente")).status_code == 404
    patentes.solicitar_evaluacion.assert_not_awaited()


async def test_evaluar_con_fallo_externo_conserva_borrador(cliente: httpx.AsyncClient, datos: Escenario, patentes: AsyncMock) -> None:
    patentes.solicitar_evaluacion.side_effect = ErrorServicioExterno("patent-sweep", ErrorServicioExterno.TIMEOUT)

    respuesta = await cliente.post(f"{FORMULA}/evaluacion-patente")

    assert respuesta.status_code == 503
    assert respuesta.json()["traceId"] == respuesta.headers["X-Trace-Id"]
    formula = datos.formulas.formulas["form-001"]
    assert formula.estado == "BORRADOR"
    assert formula.ticket_evaluacion_id is None
    assert datos.auditoria.registros[-1].trace_id == respuesta.json()["traceId"]


async def test_http_patentes_envia_el_contrato_y_exige_202(
    app: FastAPI, cliente: httpx.AsyncClient, datos: Escenario
) -> None:
    def recibir(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url == "http://patentes.prueba/recepcion"
        assert request.headers["X-Trace-Id"]
        assert json.loads(request.content) == {
            "formulaId": "form-001",
            "ticketEvaluacionId": "tck-001",
            "nombre": "Mezcla de corte",
            "aplicacionTecnica": "Corte de acero 1045",
            "componentes": [
                {"materialId": "mat-001", "nombre": "Acero", "cantidad": 2.125, "unidadMedida": "kg"},
                {"materialId": "mat-002", "nombre": "Tornillo", "cantidad": 3, "unidadMedida": "und"},
            ],
        }
        return httpx.Response(200)

    config = configuracion_de_prueba(patent_sweep_url="http://patentes.prueba", patent_sweep_ruta_evaluacion="/recepcion")
    async with httpx.AsyncClient(transport=httpx.MockTransport(recibir)) as http:
        app.dependency_overrides[obtener_cliente_patent_sweep] = lambda: PatentSweepClient(http, config)
        respuesta = await cliente.post(f"{FORMULA}/evaluacion-patente")
    assert respuesta.status_code == 503
    assert datos.formulas.formulas["form-001"].estado == "BORRADOR"


@pytest.mark.parametrize(("metodo", "ruta"), [("PATCH", "descontinuar"), ("POST", "evaluacion-patente")])
async def test_fallo_de_bd_responde_500_con_trace_id(
    cliente: httpx.AsyncClient, datos: Escenario, patentes: AsyncMock, monkeypatch: pytest.MonkeyPatch, metodo: str, ruta: str
) -> None:
    monkeypatch.setattr(datos.formulas, "obtener_para_actualizar", AsyncMock(side_effect=ErrorBaseDatos("timeout")))

    respuesta = await cliente.request(metodo, f"{FORMULA}/{ruta}")

    assert respuesta.status_code == 500
    assert respuesta.json()["traceId"] == respuesta.headers["X-Trace-Id"]
    assert datos.formulas.formulas["form-001"].estado == "BORRADOR"
    patentes.solicitar_evaluacion.assert_not_awaited()
