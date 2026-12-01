"""HU-04: inhabilitar un material con borrado lógico (DELETE /materiales/{id}).

Una o más pruebas por criterio de aceptación: código HTTP, mensaje literal del backlog y
efecto sobre el material (estado, confirmación de la transacción y auditoría).
"""

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.api import dependencies
from app.business.domain import mensajes
from app.core.exceptions import ErrorBaseDatos
from tests.dobles import AuditoriaRepositoryFalso, InventarioClientFalso, MaterialRepositoryFalso, UnitOfWorkFalsa
from tests.fabricas import FECHA, un_material

pytestmark = pytest.mark.hu

URL = "/materiales/{id_material}"


@pytest.fixture
def catalogo(app: FastAPI) -> MaterialRepositoryFalso:
    repo = MaterialRepositoryFalso(
        [
            un_material(1, nombre="Acero"),  # ACTIVO, sin fórmulas
            un_material(2, nombre="Cobre"),  # ACTIVO, se le asignan fórmulas en cada prueba
            un_material(3, nombre="Plomo", estado="INACTIVO"),
        ]
    )
    app.dependency_overrides[dependencies.obtener_repositorio_materiales] = lambda: repo
    return repo


@pytest.fixture
def inventario(app: FastAPI) -> InventarioClientFalso:
    fake = InventarioClientFalso()
    app.dependency_overrides[dependencies.obtener_cliente_inventario] = lambda: fake
    return fake


@pytest.fixture
def auditoria(app: FastAPI) -> AuditoriaRepositoryFalso:
    fake = AuditoriaRepositoryFalso()
    app.dependency_overrides[dependencies.obtener_repositorio_auditoria] = lambda: fake
    return fake


@pytest.fixture
def uow(app: FastAPI, auditoria: AuditoriaRepositoryFalso) -> UnitOfWorkFalsa:
    fake = UnitOfWorkFalsa()
    app.dependency_overrides[dependencies.obtener_unidad_de_trabajo] = lambda: fake
    return fake


def _sin_cambios(catalogo: MaterialRepositoryFalso, id_material: str, estado: str) -> None:
    material = catalogo.materiales[id_material]
    assert material.estado == estado
    assert material.fecha_actualizacion == FECHA


def _solo_se_audito_el_rechazo(uow: UnitOfWorkFalsa, auditoria: AuditoriaRepositoryFalso, codigo: int) -> None:
    """El único commit es el del registro del rechazo en la auditoría (transacción propia)."""
    assert uow.confirmaciones == 1
    assert [(a.operacion, a.resultado_http) for a in auditoria.registros] == [("INHABILITAR_MATERIAL", codigo)]


# --- c1 y c2: borrado lógico de un material ACTIVO sin fórmulas vigentes -------------


@pytest.mark.parametrize("estados", [[], ["DESCONTINUADA"], ["RECHAZADA_POR_INFRACCION"], ["DESCONTINUADA", "RECHAZADA_POR_INFRACCION"]])
async def test_c02_inhabilita_el_material_y_responde_200(
    cliente: AsyncClient, catalogo, inventario, uow, auditoria, estados: list[str]
) -> None:
    catalogo.estados_formulas["mat-002"] = estados

    r = await cliente.delete(URL.format(id_material="mat-002"))

    assert r.status_code == 200
    assert r.json() == {"materialId": "mat-002", "estado": "INACTIVO", "mensaje": "Material 'mat-002' inhabilitado exitosamente"}
    material = catalogo.materiales["mat-002"]
    assert material.estado == "INACTIVO"
    assert material.fecha_actualizacion > FECHA
    assert uow.confirmaciones == 1
    assert [(a.operacion, a.recurso_id, a.resultado_http) for a in auditoria.registros] == [("INHABILITAR_MATERIAL", "mat-002", 200)]


async def test_c02_no_envia_solicitudes_a_inventario(cliente: AsyncClient, catalogo, inventario, uow) -> None:
    r = await cliente.delete(URL.format(id_material="mat-001"))

    assert r.status_code == 200
    assert inventario.altas == []
    assert inventario.actualizaciones == []


async def test_c02_borrado_logico_el_material_sigue_consultable(cliente: AsyncClient, catalogo, inventario, uow) -> None:
    assert (await cliente.delete(URL.format(id_material="mat-001"))).status_code == 200

    r = await cliente.get(URL.format(id_material="mat-001"))

    assert r.status_code == 200
    assert r.json()["estado"] == "INACTIVO"
    assert "mat-001" in catalogo.materiales


# --- c3: estructura o parámetros no válidos -------------------------------------------


@pytest.mark.parametrize(
    "ruta, cuerpo",
    [
        ("/materiales/mat-001?forzar=true", None),
        ("/materiales/mat-001", {"estado": "INACTIVO"}),
        ("/materiales/abc", None),
        ("/materiales/mat-01", None),
        ("/materiales/MAT-001", None),
    ],
)
async def test_c03_estructura_no_valida_responde_400(cliente: AsyncClient, catalogo, inventario, uow, ruta: str, cuerpo) -> None:
    r = await cliente.request("DELETE", ruta, json=cuerpo)

    assert (r.status_code, r.json()["mensaje"]) == (400, mensajes.HU04_C3)
    assert r.json()["traceId"] == r.headers["X-Trace-Id"]
    _sin_cambios(catalogo, "mat-001", "ACTIVO")
    assert uow.confirmaciones == 0


# --- c4: material inexistente -----------------------------------------------------------


@pytest.mark.parametrize("id_material", ["mat-999", "mat-1000"])
async def test_c04_material_inexistente_responde_404(cliente: AsyncClient, catalogo, inventario, uow, auditoria, id_material: str) -> None:
    r = await cliente.delete(URL.format(id_material=id_material))

    assert r.status_code == 404
    assert r.json()["mensaje"] == f"El material solicitado con ID '{id_material}' no fue encontrado en el catálogo"
    _solo_se_audito_el_rechazo(uow, auditoria, 404)


# --- c5: material en fórmulas vigentes --------------------------------------------------


@pytest.mark.parametrize(
    "estados",
    [["BORRADOR"], ["EVALUANDO_PATENTE"], ["APROBADA"], ["DESCONTINUADA", "APROBADA"]],
)
async def test_c05_material_en_formulas_vigentes_responde_409(
    cliente: AsyncClient, catalogo, inventario, uow, auditoria, estados: list[str]
) -> None:
    catalogo.estados_formulas["mat-002"] = estados

    r = await cliente.delete(URL.format(id_material="mat-002"))

    assert (r.status_code, r.json()["mensaje"]) == (409, mensajes.HU04_C5)
    _sin_cambios(catalogo, "mat-002", "ACTIVO")
    _solo_se_audito_el_rechazo(uow, auditoria, 409)


# --- c6: material ya INACTIVO -----------------------------------------------------------


async def test_c06_material_inactivo_responde_409(cliente: AsyncClient, catalogo, inventario, uow, auditoria) -> None:
    r = await cliente.delete(URL.format(id_material="mat-003"))

    assert (r.status_code, r.json()["mensaje"]) == (409, "El material 'mat-003' ya se encuentra en estado INACTIVO")
    _sin_cambios(catalogo, "mat-003", "INACTIVO")
    _solo_se_audito_el_rechazo(uow, auditoria, 409)


async def test_c06_una_segunda_inhabilitacion_responde_409(cliente: AsyncClient, catalogo, inventario, uow) -> None:
    assert (await cliente.delete(URL.format(id_material="mat-001"))).status_code == 200

    r = await cliente.delete(URL.format(id_material="mat-001"))

    assert (r.status_code, r.json()["mensaje"]) == (409, mensajes.formatear(mensajes.HU04_C6, id_material="mat-001"))


# --- c7: fallo de la base de datos ------------------------------------------------------


async def test_c07_fallo_en_el_commit_revierte_y_responde_500(cliente: AsyncClient, catalogo, inventario, uow) -> None:
    # El doble no deshace el cambio en memoria; la reversión real la prueba tests/integration.
    uow.fallar_en_commit = True

    r = await cliente.delete(URL.format(id_material="mat-001"))

    assert (r.status_code, r.json()["mensaje"]) == (500, mensajes.HU04_C7)
    assert r.json()["traceId"] == r.headers["X-Trace-Id"]
    assert uow.confirmaciones == 0
    assert uow.reversiones >= 1


async def test_c07_timeout_al_leer_responde_500(cliente: AsyncClient, catalogo, inventario, uow, monkeypatch: pytest.MonkeyPatch) -> None:
    async def lectura_lenta(*_: object, **__: object) -> None:
        raise ErrorBaseDatos("timeout > 5 s")

    monkeypatch.setattr(catalogo, "obtener_por_id", lectura_lenta)

    r = await cliente.delete(URL.format(id_material="mat-001"))

    assert (r.status_code, r.json()["mensaje"]) == (500, mensajes.HU04_C7)
    _sin_cambios(catalogo, "mat-001", "ACTIVO")
