"""Consulta (HU-06), registro (HU-05), modificación (HU-07) y transiciones de estado de fórmulas."""

import re
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from app.api.dependencies import obtener_cliente_patent_sweep, obtener_formula_service
from app.api.schemas.comun import respuestas_error
from app.api.schemas.formulas import (
    ConsultaAprobadas,
    ConsultaFormulas,
    DictamenPatenteRespuesta,
    DictamenPatenteSolicitud,
    EvaluacionPatenteRespuesta,
    FichaFormula,
    FormulaActualizarSolicitud,
    FormulaAprobada,
    FormulaCrearSolicitud,
    FormulaEdicionRespuesta,
    FormulaEstadoRespuesta,
    FormulaRegistradaRespuesta,
    FormulaResumen,
    ListaFormulas,
    ListaFormulasAprobadas,
)
from app.api.seguridad import autenticar
from app.business.domain import mensajes
from app.business.domain.enums import EstadoFormula
from app.business.services.formula_service import TAMANO_PAGINA, FormulaService
from app.core.exceptions import RecursoNoEncontradoError, SolicitudInvalidaError
from app.infraestructure.interfaces.patent_sweep_client import IPatentSweepClient

# TT-01: toda ruta de /formulas exige API key.
router = APIRouter(prefix="/formulas", tags=["Fórmulas"], dependencies=[Depends(autenticar)])
Servicio = Annotated[FormulaService, Depends(obtener_formula_service)]
ID_FORMULA = re.compile(r"form-[0-9]{3,6}")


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


@router.get(
    "",
    summary="Listar fórmulas (HU-06)",
    description=(
        "Búsqueda por código o nombre y filtros combinables por estado, fechas (DD/MM/AAAA, UTC) y materiales "
        "usados. Ordena por fecha de última actualización descendente, en páginas de 10."
    ),
    responses=respuestas_error(400, 500),
    response_model_exclude_none=True,
)
async def listar_formulas(consulta: Annotated[ConsultaFormulas, Query()], servicio: Servicio) -> ListaFormulas:
    formulas, total = await servicio.listar(consulta.a_filtros(), consulta.pagina)
    return ListaFormulas(
        pagina=consulta.pagina,
        tamano_pagina=TAMANO_PAGINA,
        total_registros=total,
        total_paginas=(total + TAMANO_PAGINA - 1) // TAMANO_PAGINA,
        formulas=[FormulaResumen.desde_formula(f) for f in formulas],
        mensaje=mensajes.HU06_C6_1 if total == 0 else None,
    )


@router.get(
    "/{id}",
    summary="Consultar la ficha técnica de una fórmula (HU-06)",
    description="Incluye los componentes y, si la fórmula fue rechazada por infracción, las patentes en conflicto.",
    responses=respuestas_error(404, 500),
    response_model_exclude_none=True,
)
async def consultar_formula(id: str, servicio: Servicio) -> FichaFormula:
    if not ID_FORMULA.fullmatch(id):  # c6.2: un ID sin el formato form-NNN tampoco existe
        raise RecursoNoEncontradoError(mensajes.formatear(mensajes.HU06_C6_2, ID=id))
    return FichaFormula.desde_formula(await servicio.consultar(id))


@router.post(
    "",
    status_code=201,
    response_model=FormulaRegistradaRespuesta,
    summary="Registrar una fórmula (HU-05)",
    description="Registra una fórmula en BORRADOR con al menos dos materiales activos. No modifica existencias.",
    responses=respuestas_error(400, 409, 422, 500),
)
async def registrar_formula(solicitud: FormulaCrearSolicitud, servicio: Servicio) -> FormulaRegistradaRespuesta:
    resultado = await servicio.registrar(solicitud.a_comando())
    return FormulaRegistradaRespuesta.con_mensaje(resultado.datos, resultado.mensaje or "")


def _id_para_edicion(id: str) -> str:
    if not ID_FORMULA.fullmatch(id):
        raise RecursoNoEncontradoError(mensajes.HU07_NO_ENCONTRADA)
    return id


IdParaEdicion = Annotated[str, Depends(_id_para_edicion)]


@router.get(
    "/{id}/edicion",
    summary="Cargar los datos para modificar una fórmula (HU-07)",
    responses=respuestas_error(404, 409, 500),
)
async def cargar_edicion(id: IdParaEdicion, servicio: Servicio) -> FormulaEdicionRespuesta:
    return FormulaEdicionRespuesta.desde_formula(await servicio.cargar_edicion(id))


@router.put(
    "/{id}",
    summary="Modificar una fórmula (HU-07)",
    description="Actualiza el nombre, la aplicación técnica y la composición. Solo admite fórmulas en BORRADOR o rechazadas.",
    responses=respuestas_error(400, 404, 409, 422, 500),
)
async def actualizar_formula(id: IdParaEdicion, solicitud: FormulaActualizarSolicitud, servicio: Servicio) -> FormulaRegistradaRespuesta:
    resultado = await servicio.actualizar(id, solicitud.a_comando())
    return FormulaRegistradaRespuesta.con_mensaje(resultado.datos, resultado.mensaje or "", ordenar_componentes=True)


@router.patch(
    "/{id}/descontinuar",
    summary="Descontinuar una fórmula (HU-08)",
    responses=respuestas_error(400, 404, 409, 500),
)
async def descontinuar_formula(id: str, request: Request, servicio: Servicio) -> FormulaEstadoRespuesta:
    if not ID_FORMULA.fullmatch(id) or request.query_params or await request.body():
        raise SolicitudInvalidaError(mensajes.HU08_SOLICITUD_INVALIDA)
    resultado = await servicio.descontinuar(id)
    return FormulaEstadoRespuesta(
        formula_id=resultado.datos.id_formula,
        estado=EstadoFormula(resultado.datos.estado),
        mensaje=resultado.mensaje or "",
    )


@router.post(
    "/{id}/evaluacion-patente",
    status_code=202,
    summary="Solicitar evaluación de patente (HU-09)",
    responses=respuestas_error(404, 409, 422, 500, 503),
)
async def solicitar_evaluacion_patente(
    id: str,
    servicio: Servicio,
    patentes: Annotated[IPatentSweepClient, Depends(obtener_cliente_patent_sweep)],
) -> EvaluacionPatenteRespuesta:
    if not ID_FORMULA.fullmatch(id):
        raise RecursoNoEncontradoError(mensajes.HU09_NO_ENCONTRADA)
    identificador, ticket = await servicio.solicitar_evaluacion(id, patentes)
    return EvaluacionPatenteRespuesta(
        formula_id=identificador,
        ticket_evaluacion_id=ticket,
        estado=EstadoFormula.EVALUANDO_PATENTE,
        mensaje=mensajes.formatear(mensajes.HU09_EXITO, ticketEvaluacionId=ticket),
    )


@router.post(
    "/{id}/dictamen-patente",
    summary="Registrar dictamen legal de patente (HU-10)",
    responses=respuestas_error(400, 404, 409, 500),
)
async def registrar_dictamen_patente(id: str, solicitud: DictamenPatenteSolicitud, servicio: Servicio) -> DictamenPatenteRespuesta:
    if not re.fullmatch(r"form-[0-9]{3,6}", id):
        raise RecursoNoEncontradoError(mensajes.formatear(mensajes.HU10_C5, id_formula=id))
    resultado = await servicio.registrar_dictamen(id, solicitud.a_dictamen())
    return DictamenPatenteRespuesta(
        formula_id=resultado.datos.id_formula,
        ticket_evaluacion_id=solicitud.ticket_evaluacion_id,
        estado=EstadoFormula(resultado.datos.estado),
        mensaje=resultado.mensaje or "",
    )
