"""HU-10 contra PostgreSQL: atomicidad, concurrencia y dictamen persistido."""

import asyncio
from unittest.mock import AsyncMock

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import obtener_cliente_patent_sweep
from app.business.domain import mensajes
from app.infraestructure.models import Auditoria, Formula
from app.infraestructure.unit_of_work import UnitOfWork
from tests.hu.test_hu05_registrar_formula import _cuerpo
from tests.hu.test_hu10_dictamen_patente import BARRIDO, DICTAMEN, PATENTE, RUTA
from tests.integration.test_formula_api import cliente_formula as cliente_formula


async def preparar_evaluacion(cliente: httpx.AsyncClient) -> None:
    assert (await cliente.post("/formulas", json=_cuerpo())).status_code == 201
    cliente._transport.app.dependency_overrides[obtener_cliente_patent_sweep] = lambda: AsyncMock()
    assert (await cliente.post("/formulas/form-001/evaluacion-patente")).status_code == 202


@pytest.mark.parametrize("infraccion", [False, True])
async def test_dictamen_y_auditoria_persisten_juntos(
    cliente_formula: httpx.AsyncClient, otra_sesion: AsyncSession, infraccion: bool
) -> None:
    await preparar_evaluacion(cliente_formula)
    cuerpo = {**DICTAMEN, "resultado": "INFRACCION", "patentesEnConflicto": [PATENTE]} if infraccion else DICTAMEN
    respuesta = await cliente_formula.post(RUTA, json=cuerpo)
    assert respuesta.status_code == 200
    formula = (await otra_sesion.scalars(select(Formula))).one()
    assert formula.estado == ("RECHAZADA_POR_INFRACCION" if infraccion else "APROBADA")
    assert formula.ticket_evaluacion_id == "tck-001"
    assert formula.dictamen_legal == cuerpo
    registro = (await otra_sesion.scalars(select(Auditoria).where(Auditoria.operacion == "REGISTRAR_DICTAMEN_PATENTE"))).one()
    assert registro.detalle == cuerpo
    assert registro.trace_id == respuesta.headers["X-Trace-Id"]


async def test_dictamenes_simultaneos_solo_permiten_un_resultado(cliente_formula: httpx.AsyncClient, otra_sesion: AsyncSession) -> None:
    await preparar_evaluacion(cliente_formula)
    rechazo = {**DICTAMEN, "resultado": "INFRACCION", "patentesEnConflicto": [PATENTE]}
    respuestas = await asyncio.gather(cliente_formula.post(RUTA, json=DICTAMEN), cliente_formula.post(RUTA, json=rechazo))
    assert sorted(r.status_code for r in respuestas) == [200, 409]
    formula = (await otra_sesion.scalars(select(Formula))).one()
    assert formula.dictamen_legal == (DICTAMEN if formula.estado == "APROBADA" else rechazo)
    registros = (
        await otra_sesion.scalars(
            select(Auditoria).where(
                Auditoria.operacion == "REGISTRAR_DICTAMEN_PATENTE",
                Auditoria.resultado_http == 200,
            )
        )
    ).all()
    assert len(registros) == 1


@pytest.mark.parametrize("fallo", ["timeout", "persistencia"])
async def test_fallo_despues_de_flush_revierte_estado_dictamen_y_auditoria(
    cliente_formula: httpx.AsyncClient, otra_sesion: AsyncSession, monkeypatch: pytest.MonkeyPatch, fallo: str
) -> None:
    await preparar_evaluacion(cliente_formula)
    anterior = (await otra_sesion.scalars(select(Formula))).one().fecha_actualizacion
    await otra_sesion.rollback()

    async def confirmar_con_fallo(self: UnitOfWork) -> None:
        await self._sesion.flush()
        if fallo == "persistencia":
            await self._sesion.execute(text("UPDATE formula SET version = 0 WHERE id_formula = 'form-001'"))
        # Mismo timeout de PostgreSQL que producción, acortado para esta prueba.
        await self._sesion.execute(text("SET LOCAL statement_timeout = '50ms'"))
        await self._sesion.execute(text("SELECT pg_sleep(0.2)"))

    monkeypatch.setattr(UnitOfWork, "commit", confirmar_con_fallo)
    respuesta = await cliente_formula.post(RUTA, json=DICTAMEN)
    assert (respuesta.status_code, respuesta.json()["mensaje"]) == (500, mensajes.HU10_C7)
    formula = (await otra_sesion.scalars(select(Formula))).one()
    assert formula.estado == "EVALUANDO_PATENTE"
    assert formula.dictamen_legal is None
    assert formula.fecha_actualizacion == anterior
    registros = (await otra_sesion.scalars(select(Auditoria).where(Auditoria.operacion == "REGISTRAR_DICTAMEN_PATENTE"))).all()
    assert registros == []


async def test_barrido_sin_ticket_rechaza_formula_aprobada_en_postgresql(
    cliente_formula: httpx.AsyncClient, otra_sesion: AsyncSession
) -> None:
    await preparar_evaluacion(cliente_formula)
    assert (await cliente_formula.post(RUTA, json=DICTAMEN)).status_code == 200
    respuesta = await cliente_formula.post(RUTA, json=BARRIDO)
    assert (respuesta.status_code, respuesta.json()["estado"]) == (200, "RECHAZADA_POR_INFRACCION")
    formula = (await otra_sesion.scalars(select(Formula))).one()
    assert formula.estado == "RECHAZADA_POR_INFRACCION"
    assert formula.dictamen_legal == {"ticketEvaluacionId": None, **BARRIDO}
