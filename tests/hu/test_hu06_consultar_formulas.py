"""HU-06: consultar fórmulas (GET /formulas y GET /formulas/{id}).

Una o más pruebas por criterio de aceptación, recorriendo schema, ruta y servicio con el
repositorio en memoria.
"""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI

from app.api.dependencies import obtener_formula_service
from app.business.domain import mensajes
from app.business.domain.mensajes import formatear
from app.core.exceptions import ErrorBaseDatos
from app.infraestructure.models import Formula, FormulaComponente, Material
from tests.fabricas import un_material
from tests.hu.test_hu05_registrar_formula import Escenario

pytestmark = pytest.mark.hu

URL = "/formulas"
DIA = datetime(2026, 11, 20, 15, 0, tzinfo=UTC)


@pytest.fixture
def escenario(app: FastAPI) -> Iterator[Escenario]:
    datos = Escenario()
    datos.materiales.sembrar(un_material(3, nombre="Grafito", unidad_medida="g"))
    app.dependency_overrides[obtener_formula_service] = datos.servicio
    yield datos
    app.dependency_overrides.clear()


def agregar(
    escenario: Escenario,
    numero: int,
    nombre: str,
    *,
    estado: str = "BORRADOR",
    registro: datetime = DIA,
    actualizacion: datetime | None = None,
    materiales: tuple[int, ...] = (1, 2),
    dictamen: dict[str, Any] | None = None,
) -> Formula:
    catalogo: dict[str, Material] = escenario.materiales.materiales
    formula = Formula(
        id_formula=f"form-{numero:03d}",
        nombre=nombre,
        aplicacion_tecnica=f"Aplicación de {nombre}",
        version=1,
        estado=estado,
        fecha_registro=registro,
        fecha_actualizacion=actualizacion or registro,
        dictamen_legal=dictamen,
        componentes=[
            FormulaComponente(id_material=f"mat-{m:03d}", cantidad=Decimal(m), material=catalogo[f"mat-{m:03d}"]) for m in materiales
        ],
    )
    escenario.formulas.formulas[formula.id_formula] = formula
    return formula


def codigos(respuesta: httpx.Response) -> list[str]:
    return [f["formulaId"] for f in respuesta.json()["formulas"]]


# --- c1 y c2: listado, orden y paginación ----------------------------------------------


async def test_c02_presenta_las_columnas_del_listado(cliente: httpx.AsyncClient, escenario: Escenario) -> None:
    agregar(escenario, 1, "Mezcla de corte", estado="APROBADA", actualizacion=DIA + timedelta(hours=2))

    r = await cliente.get(URL)

    assert r.status_code == 200
    assert r.json() == {
        "pagina": 1,
        "tamanoPagina": 10,
        "totalRegistros": 1,
        "totalPaginas": 1,
        "formulas": [
            {
                "formulaId": "form-001",
                "nombre": "Mezcla de corte",
                "aplicacionTecnica": "Aplicación de Mezcla de corte",
                "estado": "APROBADA",
                "fechaUltimaActualizacion": "2026-11-20T17:00:00Z",
            }
        ],
    }


async def test_c02_ordena_por_ultima_actualizacion_descendente(cliente: httpx.AsyncClient, escenario: Escenario) -> None:
    agregar(escenario, 1, "Primera", actualizacion=DIA + timedelta(days=2))
    agregar(escenario, 2, "Segunda", actualizacion=DIA)
    agregar(escenario, 3, "Tercera", actualizacion=DIA + timedelta(days=5))

    assert codigos(await cliente.get(URL)) == ["form-003", "form-001", "form-002"]


async def test_c02_pagina_de_10_registros(cliente: httpx.AsyncClient, escenario: Escenario) -> None:
    for numero in range(1, 13):
        agregar(escenario, numero, "Mezcla " + "x" * numero, actualizacion=DIA + timedelta(minutes=numero))

    primera = (await cliente.get(URL)).json()
    segunda = (await cliente.get(URL, params={"pagina": 2})).json()

    assert (primera["totalRegistros"], primera["totalPaginas"], len(primera["formulas"])) == (12, 2, 10)
    assert primera["formulas"][0]["formulaId"] == "form-012"
    assert (segunda["pagina"], [f["formulaId"] for f in segunda["formulas"]]) == (2, ["form-002", "form-001"])


# --- c1: búsqueda y filtros combinables -------------------------------------------------


@pytest.mark.parametrize(
    "buscar, esperados",
    [
        ("form-00", ["form-002", "form-001"]),
        ("FORM-002", ["form-002"]),
        ("corte", ["form-001"]),
        ("MEZCLA", ["form-002", "form-001"]),
        ("  pulido  ", ["form-002"]),
        ("", ["form-002", "form-001"]),
    ],
)
async def test_c01_busca_por_codigo_o_nombre_sin_distinguir_mayusculas(
    cliente: httpx.AsyncClient, escenario: Escenario, buscar: str, esperados: list[str]
) -> None:
    agregar(escenario, 1, "Mezcla de corte")
    agregar(escenario, 2, "Mezcla de pulido", actualizacion=DIA + timedelta(hours=1))

    assert codigos(await cliente.get(URL, params={"buscar": buscar})) == esperados


async def test_c01_filtra_por_estado(cliente: httpx.AsyncClient, escenario: Escenario) -> None:
    agregar(escenario, 1, "Uno", estado="APROBADA")
    agregar(escenario, 2, "Dos", estado="BORRADOR")

    assert codigos(await cliente.get(URL, params={"estado": "APROBADA"})) == ["form-001"]


async def test_c01_rangos_de_fecha_incluyen_ambos_extremos(cliente: httpx.AsyncClient, escenario: Escenario) -> None:
    agregar(escenario, 1, "Antes", registro=datetime(2026, 11, 9, 23, 59, tzinfo=UTC))
    agregar(escenario, 2, "Inicio", registro=datetime(2026, 11, 10, 0, 0, tzinfo=UTC))
    agregar(escenario, 3, "Final", registro=datetime(2026, 11, 15, 23, 59, 59, tzinfo=UTC))
    agregar(escenario, 4, "Despues", registro=datetime(2026, 11, 16, 0, 0, tzinfo=UTC))

    r = await cliente.get(URL, params={"fechaRegistroDesde": "10/11/2026", "fechaRegistroHasta": "15/11/2026"})

    assert sorted(codigos(r)) == ["form-002", "form-003"]


async def test_c01_filtra_por_fecha_de_ultima_actualizacion(cliente: httpx.AsyncClient, escenario: Escenario) -> None:
    agregar(escenario, 1, "Vieja", actualizacion=datetime(2026, 11, 1, tzinfo=UTC))
    agregar(escenario, 2, "Nueva", actualizacion=datetime(2026, 11, 28, tzinfo=UTC))

    assert codigos(await cliente.get(URL, params={"fechaUltimaActualizacionDesde": "20/11/2026"})) == ["form-002"]
    assert codigos(await cliente.get(URL, params={"fechaUltimaActualizacionHasta": "20/11/2026"})) == ["form-001"]


async def test_c01_materiales_usados_exige_todos_los_seleccionados(cliente: httpx.AsyncClient, escenario: Escenario) -> None:
    agregar(escenario, 1, "Con acero y tornillo", materiales=(1, 2))
    agregar(escenario, 2, "Con acero y grafito", materiales=(1, 3), actualizacion=DIA + timedelta(hours=1))

    assert codigos(await cliente.get(URL, params=[("materiales", "mat-001")])) == ["form-002", "form-001"]
    assert codigos(await cliente.get(URL, params=[("materiales", "mat-001"), ("materiales", "mat-003")])) == ["form-002"]
    assert codigos(await cliente.get(URL, params=[("materiales", "mat-999")])) == []


async def test_c01_los_filtros_se_combinan(cliente: httpx.AsyncClient, escenario: Escenario) -> None:
    agregar(escenario, 1, "Mezcla de corte", estado="APROBADA", materiales=(1, 3))
    agregar(escenario, 2, "Mezcla de pulido", estado="APROBADA", materiales=(1, 2))
    agregar(escenario, 3, "Mezcla de corte fino", estado="BORRADOR", materiales=(1, 3))

    r = await cliente.get(URL, params=[("buscar", "corte"), ("estado", "APROBADA"), ("materiales", "mat-003")])

    assert codigos(r) == ["form-001"]


# --- c3 y c4: ficha técnica ---------------------------------------------------------------


async def test_c03_ficha_tecnica_con_componentes(cliente: httpx.AsyncClient, escenario: Escenario) -> None:
    agregar(escenario, 1, "Mezcla de corte", estado="APROBADA", actualizacion=DIA + timedelta(days=1), materiales=(2, 1))

    r = await cliente.get(f"{URL}/form-001")

    assert r.status_code == 200
    assert r.json() == {
        "formulaId": "form-001",
        "nombre": "Mezcla de corte",
        "aplicacionTecnica": "Aplicación de Mezcla de corte",
        "version": 1,
        "estado": "APROBADA",
        "fechaRegistro": "2026-11-20T15:00:00Z",
        "fechaUltimaActualizacion": "2026-11-21T15:00:00Z",
        "componentes": [
            {"sku": "MP-00001", "nombre": "Acero", "cantidad": 1, "unidadMedida": "kg"},
            {"sku": "MP-00002", "nombre": "Tornillo", "cantidad": 2, "unidadMedida": "und"},
        ],
    }


async def test_c04_rechazada_por_infraccion_incluye_las_patentes(cliente: httpx.AsyncClient, escenario: Escenario) -> None:
    patentes = [{"conflictoId": "001234", "titulo": "Método de corte 123"}, {"conflictoId": "998877", "titulo": "Aleación A"}]
    dictamen = {"ticketEvaluacionId": "tck-001", "resultado": "INFRACCION", "patentesEnConflicto": patentes}
    agregar(escenario, 1, "Mezcla rechazada", estado="RECHAZADA_POR_INFRACCION", dictamen=dictamen)

    r = await cliente.get(f"{URL}/form-001")

    assert r.status_code == 200
    assert r.json()["patentesEnConflicto"] == patentes
    assert {"formulaId", "version", "componentes"} <= r.json().keys()


@pytest.mark.parametrize("estado", ["BORRADOR", "EVALUANDO_PATENTE", "APROBADA", "DESCONTINUADA"])
async def test_c04_otros_estados_no_incluyen_patentes(cliente: httpx.AsyncClient, escenario: Escenario, estado: str) -> None:
    agregar(escenario, 1, "Mezcla", estado=estado)

    assert "patentesEnConflicto" not in (await cliente.get(f"{URL}/form-001")).json()


# --- c5: parámetros no válidos (sin consultar la BD) -----------------------------------


@pytest.mark.parametrize(
    "parametros, mensaje",
    [
        ({"buscar": "corte; DROP"}, formatear(mensajes.HU06_C5_1, NombreParametro="buscar")),
        ({"pagina": "abc"}, formatear(mensajes.HU06_C5_1, NombreParametro="pagina")),
        ({"pagina": "0"}, formatear(mensajes.HU06_C5_1, NombreParametro="pagina")),
        ({"orden": "nombre"}, formatear(mensajes.HU06_C5_1, NombreParametro="orden")),
        ({"materiales": "acero"}, formatear(mensajes.HU06_C5_1, NombreParametro="materiales")),
        ({"fechaRegistroDesde": "2026-11-10"}, formatear(mensajes.HU06_C5_2, NombreFiltro="Fecha de registro desde")),
        ({"fechaRegistroHasta": "31/02/2026"}, formatear(mensajes.HU06_C5_2, NombreFiltro="Fecha de registro hasta")),
        (
            {"fechaUltimaActualizacionDesde": "1/12/2026"},
            formatear(mensajes.HU06_C5_2, NombreFiltro="Fecha de última actualización desde"),
        ),
        (
            {"fechaRegistroDesde": "15/11/2026", "fechaRegistroHasta": "10/11/2026"},
            formatear(mensajes.HU06_C5_3, NombreFiltro="Fecha de registro"),
        ),
        (
            {"fechaUltimaActualizacionDesde": "02/12/2026", "fechaUltimaActualizacionHasta": "01/12/2026"},
            formatear(mensajes.HU06_C5_3, NombreFiltro="Fecha de última actualización"),
        ),
        ({"estado": "ACTIVA"}, formatear(mensajes.HU06_C5_4, Estado="ACTIVA")),
        ({"buscar": "a" * 81}, mensajes.HU06_C5_5),
    ],
)
async def test_c05_parametro_no_valido_responde_400_sin_consultar(
    cliente: httpx.AsyncClient, escenario: Escenario, monkeypatch: pytest.MonkeyPatch, parametros: dict[str, str], mensaje: str
) -> None:
    listar = AsyncMock()
    monkeypatch.setattr(escenario.formulas, "listar", listar)

    r = await cliente.get(URL, params=parametros)

    assert (r.status_code, r.json()["mensaje"]) == (400, mensaje)
    assert r.json()["traceId"] == r.headers["X-Trace-Id"]
    listar.assert_not_awaited()


async def test_c05_limites_validos(cliente: httpx.AsyncClient, escenario: Escenario) -> None:
    parametros = {"buscar": "a" * 80, "fechaRegistroDesde": "10/11/2026", "fechaRegistroHasta": "10/11/2026", "pagina": "+1"}
    assert (await cliente.get(URL, params=parametros)).status_code == 200
    assert (await cliente.get(URL, params={"fechaRegistroHasta": "31/12/9999"})).status_code == 200


# --- c6: sin resultados -----------------------------------------------------------------


async def test_c06_1_sin_resultados_responde_lista_vacia_y_mensaje(cliente: httpx.AsyncClient, escenario: Escenario) -> None:
    agregar(escenario, 1, "Mezcla de corte")

    r = await cliente.get(URL, params={"buscar": "inexistente"})

    assert r.status_code == 200
    assert r.json() == {
        "pagina": 1,
        "tamanoPagina": 10,
        "totalRegistros": 0,
        "totalPaginas": 0,
        "formulas": [],
        "mensaje": "No se encontraron fórmulas que coincidan con los criterios indicados",
    }


@pytest.mark.parametrize("identificador", ["form-999", "abc", "FORM-001", "form-01"])
async def test_c06_2_id_inexistente_o_mal_formado_responde_404(
    cliente: httpx.AsyncClient, escenario: Escenario, identificador: str
) -> None:
    agregar(escenario, 1, "Mezcla de corte")

    r = await cliente.get(f"{URL}/{identificador}")

    assert r.status_code == 404
    assert r.json()["mensaje"] == (
        f"La fórmula solicitada con ID '{identificador}' no fue encontrada en el catálogo. Por favor, verifique el valor ingresado"
    )


# --- c7: fallo de la base de datos ------------------------------------------------------


@pytest.mark.parametrize(("metodo", "ruta"), [("listar", URL), ("obtener_por_id", f"{URL}/form-001")])
async def test_c07_fallo_de_bd_responde_500_con_trace_id(
    cliente: httpx.AsyncClient, escenario: Escenario, monkeypatch: pytest.MonkeyPatch, metodo: str, ruta: str
) -> None:
    monkeypatch.setattr(escenario.formulas, metodo, AsyncMock(side_effect=ErrorBaseDatos("timeout > 5 s")))

    r = await cliente.get(ruta)

    assert (r.status_code, r.json()["mensaje"]) == (500, mensajes.HU06_C7)
    assert r.json()["traceId"] == r.headers["X-Trace-Id"]


async def test_las_consultas_no_se_auditan(cliente: httpx.AsyncClient, escenario: Escenario) -> None:
    agregar(escenario, 1, "Mezcla de corte")

    assert (await cliente.get(URL)).status_code == 200
    assert (await cliente.get(f"{URL}/form-001")).status_code == 200
    assert (await cliente.get(f"{URL}/form-999")).status_code == 404
    assert escenario.auditoria.registros == []
