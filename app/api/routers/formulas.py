"""Registro de fórmulas y consulta de aprobadas para Patent Sweep."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import obtener_formula_service
from app.api.schemas.comun import respuestas_error
from app.api.schemas.formulas import (
    ConsultaAprobadas,
    FormulaAprobada,
    FormulaCrearSolicitud,
    FormulaRegistradaRespuesta,
    ListaFormulasAprobadas,
)
from app.business.domain import mensajes
from app.business.services.formula_service import FormulaService

router = APIRouter(prefix="/formulas", tags=["Fórmulas"])
Servicio = Annotated[FormulaService, Depends(obtener_formula_service)]


@router.get(
    "/aprobadas", summary="Consultar fórmulas aprobadas (HU-11)",
    description="Patent Sweep consulta la composición actual de las fórmulas aprobadas.",
    responses=respuestas_error(400, 500), response_model_exclude_none=True,
)
async def listar_aprobadas(consulta: Annotated[ConsultaAprobadas, Query()], servicio: Servicio) -> ListaFormulasAprobadas:
    tamano = consulta.tamano_pagina
    formulas, total = await servicio.listar_aprobadas(consulta.pagina, tamano)
    return ListaFormulasAprobadas(
        pagina=consulta.pagina, tamano_pagina=tamano, total_registros=total,
        total_paginas=(total + tamano - 1) // tamano,
        formulas=[FormulaAprobada.desde_formula(f) for f in formulas],
        mensaje=mensajes.HU11_VACIO if total == 0 else None,
    )


@router.post(
    "", status_code=201, response_model=FormulaRegistradaRespuesta,
    summary="Registrar una fórmula (HU-05)",
    description="Registra una fórmula en BORRADOR con al menos dos materiales activos. No modifica existencias.",
    responses=respuestas_error(400, 409, 422, 500),
)
async def registrar_formula(solicitud: FormulaCrearSolicitud, servicio: Servicio) -> FormulaRegistradaRespuesta:
    resultado = await servicio.registrar(solicitud.a_comando())
    return FormulaRegistradaRespuesta.con_mensaje(resultado.datos, resultado.mensaje or "")
