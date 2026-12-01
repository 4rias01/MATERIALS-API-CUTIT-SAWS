"""Validación previa a la lectura y trazabilidad de HU-11."""

import asyncio
import logging
from decimal import Decimal
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI

from app.api.dependencies import obtener_repositorio_formulas
from app.business.domain import mensajes
from app.core.exceptions import ErrorBaseDatos
from app.infraestructure.interfaces import IFormulaRepository
from app.infraestructure.models import Formula, FormulaComponente
from tests.dobles.formulas import FormulaRepositoryFalso
from tests.fabricas import FECHA, un_material

pytestmark = pytest.mark.hu
RUTA = "/formulas/aprobadas"


@pytest.fixture
def repositorio(app: FastAPI) -> AsyncMock:
    repo = AsyncMock(spec=IFormulaRepository)
    app.dependency_overrides[obtener_repositorio_formulas] = lambda: repo
    return repo


@pytest.mark.parametrize("consulta, mensaje", [
    ("pagina=0", mensajes.HU11_PAGINA),
    ("pagina=1.0", mensajes.HU11_PAGINA),
    ("tamanoPagina=0", mensajes.HU11_TAMANO),
    ("tamanoPagina=101", mensajes.HU11_TAMANO),
    ("tamanoPagina=abc", mensajes.HU11_TAMANO),
])
async def test_c6_parametro_invalido_no_consulta_bd(cliente, repositorio, consulta, mensaje):
    respuesta = await cliente.get(f"{RUTA}?{consulta}")
    assert respuesta.status_code == 400
    assert respuesta.json()["mensaje"] == mensaje
    repositorio.listar_aprobadas.assert_not_awaited()


@pytest.mark.parametrize("lento", [False, True], ids=["error-lectura", "timeout"])
async def test_c9_error_de_lectura_con_trace_id(cliente: httpx.AsyncClient, repositorio, caplog, lento):
    async def lectura(pagina, tamano):
        if lento:
            await asyncio.sleep(10)
            pytest.fail("Debió vencer el plazo de cinco segundos")
        raise ErrorBaseDatos("Lectura interrumpida")

    repositorio.listar_aprobadas.side_effect = lectura
    with caplog.at_level(logging.ERROR):
        respuesta = await cliente.get(RUTA)
    assert respuesta.status_code == 500
    trace_id = respuesta.headers["X-Trace-Id"]
    assert respuesta.json() == {"mensaje": mensajes.HU11_ERROR_BD, "traceId": trace_id}
    assert any(getattr(r, "trace_id", None) == trace_id and r.levelno == logging.ERROR for r in caplog.records)

async def test_c1_a_c5_c7_c8_consulta_de_patent_sweep(cliente, app):
    repo = FormulaRepositoryFalso()
    app.dependency_overrides[obtener_repositorio_formulas] = lambda: repo
    vacia = await cliente.get(RUTA)
    assert vacia.status_code == 200
    assert vacia.json() == {
        "pagina": 1, "tamanoPagina": 50, "totalRegistros": 0, "totalPaginas": 0,
        "formulas": [], "mensaje": mensajes.HU11_VACIO,
    }
    for numero, estado in [(3, "APROBADA"), (2, "BORRADOR"), (1, "APROBADA")]:
        formula = Formula(
            id_formula=f"form-{numero:03d}", nombre="Mezcla", aplicacion_tecnica="Corte", version=2,
            estado=estado, fecha_actualizacion=FECHA,
            componentes=[FormulaComponente(id_material="mat-001", material=un_material(1, nombre="Acero"), cantidad=Decimal("2.125"))],
        )
        await repo.agregar(formula)
    pagina = (await cliente.get(RUTA, params={"tamanoPagina": 1})).json()
    assert pagina == {
        "pagina": 1, "tamanoPagina": 1, "totalRegistros": 2, "totalPaginas": 2,
        "formulas": [{
            "formulaId": "form-001", "nombre": "Mezcla", "aplicacionTecnica": "Corte", "estado": "APROBADA",
            "version": 2, "fechaUltimaActualizacion": "2026-10-20T15:30:00Z",
            "componentes": [{"materialId": "mat-001", "sku": "MP-00001", "nombre": "Acero", "cantidad": 2.125, "unidadMedida": "kg"}],
        }],
    }
    fuera = await cliente.get(RUTA, params={"pagina": 3, "tamanoPagina": 1})
    assert fuera.status_code == 200
    assert fuera.json() == {"pagina": 3, "tamanoPagina": 1, "totalRegistros": 2, "totalPaginas": 2, "formulas": []}
    assert (formula.estado, formula.version, formula.fecha_actualizacion) == ("APROBADA", 2, FECHA)
    formula.estado = "DESCONTINUADA"
    actual = (await cliente.get(RUTA)).json()
    assert actual["totalRegistros"] == 1
    assert [f["formulaId"] for f in actual["formulas"]] == ["form-003"]
