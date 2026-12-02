"""HU-05 contra PostgreSQL: persistencia, restricciones, rollback y concurrencia."""

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from unittest.mock import Mock

import httpx
import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.api.dependencies import obtener_cliente_patent_sweep, obtener_repositorio_auditoria
from app.business.domain import mensajes
from app.core.exceptions import ErrorBaseDatos
from app.infraestructure.clients.patent_sweep_client import PatentSweepClient
from app.infraestructure.interfaces import IAuditoriaRepository
from app.infraestructure.models import Auditoria, Formula, FormulaComponente
from app.infraestructure.repositories import FormulaRepository, MaterialRepository
from app.infraestructure.unit_of_work import UnitOfWork
from app.main import crear_app
from tests.conftest import CABECERAS_PRUEBA, configuracion_de_prueba
from tests.fabricas import un_material
from tests.hu.test_hu05_registrar_formula import _cuerpo


async def test_transiciones_persisten_y_patentes_recibe_una_solicitud(
    cliente_formula: httpx.AsyncClient, otra_sesion: AsyncSession
) -> None:
    assert (await cliente_formula.post("/formulas", json=_cuerpo())).status_code == 201
    assert (await cliente_formula.post("/formulas", json=_cuerpo(nombre="Otra mezcla"))).status_code == 201
    solicitudes = []

    def aceptar(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/recepcion"
        assert request.headers["X-Trace-Id"]
        solicitudes.append(json.loads(request.content))
        return httpx.Response(202)

    app = cliente_formula._transport.app
    config = configuracion_de_prueba(patent_sweep_url="http://patentes.prueba", patent_sweep_ruta_evaluacion="/recepcion")
    async with httpx.AsyncClient(transport=httpx.MockTransport(aceptar)) as http:
        app.dependency_overrides[obtener_cliente_patent_sweep] = lambda: PatentSweepClient(http, config)
        ruta = "/formulas/form-001/evaluacion-patente"
        respuestas = await asyncio.gather(cliente_formula.post(ruta), cliente_formula.post(ruta))
    assert sorted(r.status_code for r in respuestas) == [202, 409]
    assert len(solicitudes) == 1
    assert solicitudes[0]["ticketEvaluacionId"] == "tck-001"
    assert solicitudes[0]["componentes"][0]["cantidad"] == 2.125 or solicitudes[0]["componentes"][1]["cantidad"] == 2.125
    assert (await cliente_formula.patch("/formulas/form-002/descontinuar")).status_code == 200
    formulas = (await otra_sesion.scalars(select(Formula).order_by(Formula.id_formula))).all()
    assert [(f.estado, f.ticket_evaluacion_id) for f in formulas] == [
        ("EVALUANDO_PATENTE", "tck-001"),
        ("DESCONTINUADA", None),
    ]


@pytest.fixture
async def cliente_formula(motor: AsyncEngine, url_base_datos: str) -> AsyncIterator[httpx.AsyncClient]:
    async with AsyncSession(motor) as sesion, UnitOfWork(sesion) as uow:
        repo = MaterialRepository(sesion)
        await repo.agregar(un_material(1, nombre="Acero"))
        await repo.agregar(un_material(2, nombre="Tornillo", unidad_medida="und"))
        await uow.commit()
    app = crear_app(configuracion_de_prueba(database_url=url_base_datos))
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://pruebas", headers=CABECERAS_PRUEBA) as cliente,
    ):
        yield cliente


async def test_registro_persiste_formula_componentes_y_auditoria(cliente_formula: httpx.AsyncClient, otra_sesion: AsyncSession) -> None:
    r = await cliente_formula.post("/formulas", json=_cuerpo())
    assert r.status_code == 201, r.json()
    formula = (await otra_sesion.scalars(select(Formula))).one()
    assert (formula.id_formula, formula.estado, formula.version) == ("form-001", "BORRADOR", 1)
    assert formula.fecha_registro == formula.fecha_actualizacion
    componentes = (await otra_sesion.scalars(select(FormulaComponente).order_by(FormulaComponente.id_material))).all()
    assert [(c.id_material, c.cantidad) for c in componentes] == [("mat-001", Decimal("2.125")), ("mat-002", Decimal(3))]
    auditoria = (await otra_sesion.scalars(select(Auditoria))).one()
    assert (auditoria.operacion, auditoria.recurso_id, auditoria.resultado_http) == ("REGISTRAR_FORMULA", "form-001", 201)


async def test_error_despues_del_flush_revierte_formula_y_componentes(
    cliente_formula: httpx.AsyncClient, otra_sesion: AsyncSession
) -> None:
    # Falla después del INSERT de fórmula y componentes, antes del commit.
    app = cliente_formula._transport.app
    auditoria = Mock(spec=IAuditoriaRepository)
    auditoria.agregar.side_effect = ErrorBaseDatos("Fallo al guardar auditoría")
    app.dependency_overrides[obtener_repositorio_auditoria] = lambda: auditoria
    r = await cliente_formula.post("/formulas", json=_cuerpo())
    assert (r.status_code, r.json()["mensaje"]) == (500, mensajes.HU05_C8)
    assert await otra_sesion.scalar(select(func.count()).select_from(Formula)) == 0
    assert await otra_sesion.scalar(select(func.count()).select_from(FormulaComponente)) == 0
    assert await otra_sesion.scalar(select(func.count()).select_from(Auditoria)) == 0


async def test_nombre_simultaneo_solo_crea_una_formula(cliente_formula: httpx.AsyncClient, otra_sesion: AsyncSession) -> None:
    respuestas = await asyncio.gather(*[cliente_formula.post("/formulas", json=_cuerpo()) for _ in range(2)])
    assert sorted(r.status_code for r in respuestas) == [201, 409]
    assert await otra_sesion.scalar(select(func.count()).select_from(Formula)) == 1
    assert await otra_sesion.scalar(select(func.count()).select_from(FormulaComponente)) == 2


async def test_repositorio_compara_nombres_y_secuencia(cliente_formula: httpx.AsyncClient, sesion: AsyncSession) -> None:
    assert (await cliente_formula.post("/formulas", json=_cuerpo(nombre="Fórmula ácida"))).status_code == 201
    repo = FormulaRepository(sesion)
    async with UnitOfWork(sesion):
        assert await repo.existe_nombre("FÓRMULA ÁCIDA")
        assert not await repo.existe_nombre("Otra fórmula")
        assert await repo.siguiente_numero() == 2


async def test_hu07_actualiza_agrega_y_retira_componentes(
    cliente_formula: httpx.AsyncClient, otra_sesion: AsyncSession,
) -> None:
    await MaterialRepository(otra_sesion).agregar(un_material(3, nombre="Cobre"))
    await otra_sesion.commit()
    assert (await cliente_formula.post("/formulas", json=_cuerpo())).status_code == 201
    ruta = "/formulas/form-001"
    cuerpo = _cuerpo(
        nombre="Mezcla mejorada",
        componentes=[{"materialId": "mat-001", "cantidad": 4.5}, {"materialId": "mat-003", "cantidad": 1}],
    )
    respuesta = await cliente_formula.put(ruta, json=cuerpo)
    assert respuesta.status_code == 200, respuesta.json()
    formula = await otra_sesion.get(Formula, "form-001")
    assert formula is not None
    assert (formula.nombre, formula.version, formula.estado) == ("Mezcla mejorada", 2, "BORRADOR")
    assert formula.fecha_actualizacion > formula.fecha_registro
    componentes = (await otra_sesion.scalars(select(FormulaComponente).order_by(FormulaComponente.id_material))).all()
    assert [(c.id_material, c.cantidad) for c in componentes] == [("mat-001", Decimal("4.5")), ("mat-003", Decimal(1))]
    ficha = await cliente_formula.get(ruta)
    assert ficha.status_code == 200
    assert ficha.json() == {campo: valor for campo, valor in respuesta.json().items() if campo != "mensaje"}
    edicion = await cliente_formula.get(f"{ruta}/edicion")
    assert edicion.status_code == 200
    assert {c["materialId"] for c in edicion.json()["componentes"]} == {"mat-001", "mat-003"}


async def test_hu07_revierte_la_actualizacion_si_hay_timeout_despues_del_flush(
    cliente_formula: httpx.AsyncClient, otra_sesion: AsyncSession, monkeypatch: pytest.MonkeyPatch,
) -> None:
    registro = await cliente_formula.post("/formulas", json=_cuerpo())
    assert registro.status_code == 201

    async def commit_lento(self: UnitOfWork) -> None:
        await self._sesion.flush()
        await self._sesion.execute(text("SET LOCAL statement_timeout = '50ms'"))
        await self._sesion.execute(text("SELECT pg_sleep(0.2)"))

    monkeypatch.setattr(UnitOfWork, "commit", commit_lento)
    cuerpo = _cuerpo(nombre="Mezcla mejorada")
    cuerpo["componentes"][0]["cantidad"] = 4.5
    respuesta = await cliente_formula.put("/formulas/form-001", json=cuerpo)
    assert (respuesta.status_code, respuesta.json()["mensaje"]) == (500, mensajes.HU07_ERROR_BD)
    formula = await otra_sesion.get(Formula, "form-001")
    assert formula is not None
    assert (formula.nombre, formula.version, formula.estado) == (_cuerpo()["nombre"], 1, "BORRADOR")
    assert formula.fecha_actualizacion == formula.fecha_registro
    componente = await otra_sesion.get(FormulaComponente, ("form-001", "mat-001"))
    assert componente is not None and componente.cantidad == Decimal("2.125")
    assert await otra_sesion.scalar(select(func.count()).select_from(Auditoria)) == 1


async def test_timeout_real_revierte_y_responde_mensaje_hu05(
    cliente_formula: httpx.AsyncClient, otra_sesion: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = FormulaRepository.agregar

    async def agregar_lento(self: FormulaRepository, formula: Formula) -> None:
        await original(self, formula)
        # Mismo mecanismo de timeout que producción, acortado solo para esta prueba.
        await self._sesion.execute(text("SET LOCAL statement_timeout = '50ms'"))
        await self._sesion.execute(text("SELECT pg_sleep(0.2)"))

    monkeypatch.setattr(FormulaRepository, "agregar", agregar_lento)
    r = await cliente_formula.post("/formulas", json=_cuerpo())
    assert (r.status_code, r.json()["mensaje"]) == (500, mensajes.HU05_C8)
    assert await otra_sesion.scalar(select(func.count()).select_from(Formula)) == 0
    assert await otra_sesion.scalar(select(func.count()).select_from(FormulaComponente)) == 0


async def test_hu11_consulta_composicion_paginada_y_estado_actual(cliente_formula: httpx.AsyncClient, otra_sesion: AsyncSession) -> None:
    ruta = "/formulas/aprobadas"
    vacia = await cliente_formula.get(ruta)
    assert vacia.status_code == 200
    assert vacia.json() == {
        "pagina": 1, "tamanoPagina": 50, "totalRegistros": 0, "totalPaginas": 0,
        "formulas": [], "mensaje": "No hay fórmulas en estado APROBADA registradas.",
    }
    for nombre in ("Primera", "Segunda", "Tercera"):
        assert (await cliente_formula.post("/formulas", json=_cuerpo(nombre=nombre))).status_code == 201
    primera, segunda, tercera = (await otra_sesion.scalars(select(Formula).order_by(Formula.id_formula))).all()
    for formula in (tercera, primera):
        formula.estado = "APROBADA"
        formula.version = 2
    await otra_sesion.commit()
    antes = [(f.estado, f.version, f.fecha_actualizacion) for f in (primera, segunda, tercera)]

    pagina = (await cliente_formula.get(ruta, params={"tamanoPagina": 1})).json()
    assert (pagina["totalRegistros"], pagina["totalPaginas"], pagina["tamanoPagina"]) == (2, 2, 1)
    assert pagina["formulas"] == [{
        "formulaId": primera.id_formula, "nombre": "Primera", "aplicacionTecnica": "Corte de acero 1045",
        "version": 2, "estado": "APROBADA", "fechaUltimaActualizacion": primera.fecha_actualizacion.isoformat().replace("+00:00", "Z"),
        "componentes": [
            {"materialId": "mat-001", "sku": "MP-00001", "nombre": "Acero", "cantidad": 2.125, "unidadMedida": "kg"},
            {"materialId": "mat-002", "sku": "MP-00002", "nombre": "Tornillo", "cantidad": 3, "unidadMedida": "und"},
        ],
    }]
    siguiente = (await cliente_formula.get(ruta, params={"pagina": 2, "tamanoPagina": 1})).json()
    assert [f["formulaId"] for f in siguiente["formulas"]] == [tercera.id_formula]
    fuera = await cliente_formula.get(ruta, params={"pagina": 3, "tamanoPagina": 1})
    assert fuera.status_code == 200
    assert fuera.json() == {"pagina": 3, "tamanoPagina": 1, "totalRegistros": 2, "totalPaginas": 2, "formulas": []}
    for formula, original in zip((primera, segunda, tercera), antes, strict=True):
        await otra_sesion.refresh(formula)
        assert (formula.estado, formula.version, formula.fecha_actualizacion) == original

    primera.estado = "DESCONTINUADA"
    await otra_sesion.commit()
    actuales = (await cliente_formula.get(ruta, params={"tamanoPagina": 100})).json()
    assert actuales["totalRegistros"] == actuales["totalPaginas"] == 1
    assert [f["formulaId"] for f in actuales["formulas"]] == [tercera.id_formula]


async def test_hu04_material_en_formula_vigente_no_se_inhabilita_hasta_descontinuarla(
    cliente_formula: httpx.AsyncClient, otra_sesion: AsyncSession
) -> None:
    assert (await cliente_formula.post("/formulas", json=_cuerpo())).status_code == 201

    r = await cliente_formula.delete("/materiales/mat-001")
    assert (r.status_code, r.json()["mensaje"]) == (409, mensajes.HU04_C5)

    assert (await cliente_formula.patch("/formulas/form-001/descontinuar")).status_code == 200
    r = await cliente_formula.delete("/materiales/mat-001")
    assert r.status_code == 200
    estados = (await otra_sesion.execute(text("SELECT id_material, estado FROM material ORDER BY id_material"))).all()
    assert [tuple(fila) for fila in estados] == [("mat-001", "INACTIVO"), ("mat-002", "ACTIVO")]


async def test_hu04_inhabilitar_y_registrar_formula_a_la_vez_no_deja_formulas_con_material_inactivo(
    cliente_formula: httpx.AsyncClient, otra_sesion: AsyncSession
) -> None:
    registro, inhabilitacion = await asyncio.gather(
        cliente_formula.post("/formulas", json=_cuerpo()), cliente_formula.delete("/materiales/mat-001")
    )

    # Gana la que bloquea primero el material: la otra ve el resultado y se rechaza.
    assert (registro.status_code, inhabilitacion.status_code) in {(201, 409), (422, 200)}
    invalidas = await otra_sesion.scalar(
        select(func.count())
        .select_from(FormulaComponente)
        .join(Formula)
        .where(Formula.estado.in_(["BORRADOR", "EVALUANDO_PATENTE", "APROBADA"]))
        .where(FormulaComponente.id_material.in_(select(text("id_material FROM material WHERE estado = 'INACTIVO'"))))
    )
    assert invalidas == 0


async def test_hu06_lista_filtra_ordena_y_pagina_en_postgres(cliente_formula: httpx.AsyncClient, sesion: AsyncSession) -> None:
    for nombre in ("Mezcla de corte", "Mezcla de pulido", "Lubricante base"):
        assert (await cliente_formula.post("/formulas", json=_cuerpo(nombre=nombre))).status_code == 201
    await sesion.execute(
        text(
            "UPDATE formula SET fecha_registro = :registro, fecha_actualizacion = :actualizacion, estado = :estado "
            "WHERE id_formula = :id"
        ),
        [
            {"id": "form-001", "registro": datetime(2026, 11, 10, 0, 0, 0, tzinfo=UTC), "actualizacion": datetime(2026, 11, 12, 0, 0, 0, tzinfo=UTC), "estado": "APROBADA"},
            {"id": "form-002", "registro": datetime(2026, 11, 15, 23, 59, 59, tzinfo=UTC), "actualizacion": datetime(2026, 11, 30, 0, 0, 0, tzinfo=UTC), "estado": "BORRADOR"},
            {"id": "form-003", "registro": datetime(2026, 11, 16, 0, 0, 0, tzinfo=UTC), "actualizacion": datetime(2026, 11, 20, 0, 0, 0, tzinfo=UTC), "estado": "APROBADA"},
        ],
    )
    await sesion.commit()

    async def codigos(**parametros: Any) -> list[str]:
        r = await cliente_formula.get("/formulas", params=parametros)
        assert r.status_code == 200, r.json()
        return [f["formulaId"] for f in r.json()["formulas"]]

    assert await codigos() == ["form-002", "form-003", "form-001"]
    assert await codigos(buscar="MEZCLA") == ["form-002", "form-001"]
    assert await codigos(buscar="form-003") == ["form-003"]
    assert await codigos(estado="APROBADA") == ["form-003", "form-001"]
    assert await codigos(fechaRegistroDesde="10/11/2026", fechaRegistroHasta="15/11/2026") == ["form-002", "form-001"]
    assert await codigos(fechaUltimaActualizacionHasta="20/11/2026") == ["form-003", "form-001"]
    assert await codigos(materiales=["mat-001", "mat-002"]) == ["form-002", "form-003", "form-001"]
    assert await codigos(materiales=["mat-001", "mat-003"]) == []
    assert await codigos(pagina=2) == []
    vacia = (await cliente_formula.get("/formulas", params={"buscar": "inexistente"})).json()
    assert (vacia["totalRegistros"], vacia["totalPaginas"], vacia["mensaje"]) == (0, 0, mensajes.HU06_C6_1)


async def test_hu06_ficha_con_componentes_y_patentes_en_postgres(cliente_formula: httpx.AsyncClient, sesion: AsyncSession) -> None:
    assert (await cliente_formula.post("/formulas", json=_cuerpo())).status_code == 201
    patentes = [{"conflictoId": "001234", "titulo": "Método de corte 123"}]
    await sesion.execute(
        text("UPDATE formula SET estado = 'RECHAZADA_POR_INFRACCION', dictamen_legal = CAST(:dictamen AS JSONB) WHERE id_formula = 'form-001'"),
        {"dictamen": json.dumps({"ticketEvaluacionId": "tck-001", "resultado": "INFRACCION", "patentesEnConflicto": patentes})},
    )
    await sesion.commit()

    r = await cliente_formula.get("/formulas/form-001")

    assert r.status_code == 200
    ficha = r.json()
    assert (ficha["estado"], ficha["version"], ficha["patentesEnConflicto"]) == ("RECHAZADA_POR_INFRACCION", 1, patentes)
    assert ficha["componentes"] == [
        {"sku": "MP-00001", "nombre": "Acero", "cantidad": 2.125, "unidadMedida": "kg"},
        {"sku": "MP-00002", "nombre": "Tornillo", "cantidad": 3, "unidadMedida": "und"},
    ]
    assert (await cliente_formula.get("/formulas/form-999")).status_code == 404
