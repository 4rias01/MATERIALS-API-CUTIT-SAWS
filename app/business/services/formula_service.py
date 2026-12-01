"""HU-05: registro transaccional de una fórmula, sin operaciones de Inventario."""

import asyncio

from app.business.domain import mensajes
from app.business.domain.dictamen_patente import DictamenPatente
from app.business.domain.enums import EstadoFormula, EstadoMaterial
from app.business.domain.eventos import TipoEvento
from app.business.domain.formulas import id_formula, validar_materiales
from app.business.domain.mensajes import formatear
from app.business.services.base import Resultado, ServicioBase, ahora, operacion_de_negocio
from app.business.services.comandos import RegistrarFormulaComando
from app.core.events import BusEventos
from app.core.exceptions import ConflictoError, ErrorBaseDatos, ErrorIntegridadDatos, RecursoNoEncontradoError, ReglaDeNegocioError
from app.infraestructure.interfaces import IAuditoriaRepository, IFormulaRepository, IMaterialRepository, IUnitOfWork
from app.infraestructure.interfaces.patent_sweep_client import IPatentSweepClient
from app.infraestructure.models import Formula, FormulaComponente

OPERACION_REGISTRAR = "REGISTRAR_FORMULA"
RECURSO = "formula"
DESCONTINUAR = "DESCONTINUAR_FORMULA"
EVALUAR = "SOLICITAR_EVALUACION_PATENTE"
REGISTRAR_DICTAMEN = "REGISTRAR_DICTAMEN_PATENTE"


class FormulaService(ServicioBase):
    def __init__(
        self,
        uow: IUnitOfWork,
        auditoria: IAuditoriaRepository,
        eventos: BusEventos,
        formulas: IFormulaRepository,
        materiales: IMaterialRepository,
    ) -> None:
        super().__init__(uow, auditoria, eventos)
        self._formulas = formulas
        self._materiales = materiales

    @operacion_de_negocio("CONSULTAR_FORMULAS_APROBADAS", RECURSO, mensaje_error_bd=mensajes.HU11_ERROR_BD)
    async def listar_aprobadas(self, pagina: int, tamano: int) -> tuple[list[Formula], int]:
        try:
            async with asyncio.timeout(5), self._uow:
                return await self._formulas.listar_aprobadas(pagina, tamano)
        except TimeoutError as exc:
            raise ErrorBaseDatos("La consulta de fórmulas aprobadas excedió el tiempo permitido") from exc

    @operacion_de_negocio(OPERACION_REGISTRAR, RECURSO, mensaje_error_bd=mensajes.HU05_C8)
    async def registrar(self, comando: RegistrarFormulaComando) -> Resultado[Formula]:
        try:
            async with self._uow:
                materiales = [await self._materiales.obtener_por_id(c.material_id) for c in comando.componentes]
                validar_materiales(comando.componentes, materiales)
                if await self._formulas.existe_nombre(comando.nombre):
                    raise _nombre_ya_registrado(comando.nombre)
                fecha = ahora()
                formula = Formula(
                    id_formula=id_formula(await self._formulas.siguiente_numero()),
                    nombre=comando.nombre,
                    aplicacion_tecnica=comando.aplicacion_tecnica,
                    version=1,
                    estado=EstadoFormula.BORRADOR.value,
                    fecha_registro=fecha,
                    fecha_actualizacion=fecha,
                    componentes=[
                        FormulaComponente(id_material=c.material_id, cantidad=c.cantidad, material=m)
                        for c, m in zip(comando.componentes, materiales, strict=True)
                    ],
                )
                await self._formulas.agregar(formula)
                self._auditar(OPERACION_REGISTRAR, RECURSO, formula.id_formula, 201)
                await self._uow.commit()
        except ErrorIntegridadDatos as exc:
            # El índice único protege también dos registros simultáneos del mismo nombre.
            if exc.restriccion != "uq_formula_nombre_lower":
                raise
            raise _nombre_ya_registrado(comando.nombre) from exc
        self._publicar(TipoEvento.FORMULA_REGISTRADA, formulaId=formula.id_formula)
        return Resultado(formula, formatear(mensajes.HU05_C6_2, {"Nombre": formula.nombre, "form-NNN": formula.id_formula}))


    @operacion_de_negocio(DESCONTINUAR, RECURSO, mensaje_error_bd=mensajes.HU08_ERROR_BD, parametro_id="identificador")
    async def descontinuar(self, identificador: str) -> Resultado[Formula]:
        async with self._uow:
            formula = await self._buscar_para_actualizar(identificador, mensajes.HU08_NO_ENCONTRADA)
            if formula.estado not in (EstadoFormula.BORRADOR, EstadoFormula.APROBADA, EstadoFormula.RECHAZADA_POR_INFRACCION):
                raise ConflictoError(mensajes.HU08_ESTADO_INVALIDO)
            formula.estado = EstadoFormula.DESCONTINUADA.value
            formula.fecha_actualizacion = ahora()
            self._auditar(DESCONTINUAR, RECURSO, identificador, 200)
            await self._uow.commit()
        return Resultado(formula, "Fórmula descontinuada exitosamente.")

    @operacion_de_negocio(
        EVALUAR,
        RECURSO,
        mensaje_error_bd=mensajes.HU09_ERROR_BD,
        mensaje_servicio_externo=mensajes.HU09_ERROR_EXTERNO,
        parametro_id="identificador",
    )
    async def solicitar_evaluacion(self, identificador: str, patentes: IPatentSweepClient) -> tuple[str, str]:
        async with self._uow:
            formula = await self._buscar_para_actualizar(identificador, mensajes.HU09_NO_ENCONTRADA)
            if formula.estado != EstadoFormula.BORRADOR:
                raise ConflictoError(formatear(mensajes.HU09_ESTADO_INVALIDO, EstadoActual=formula.estado))
            for componente in formula.componentes:
                if componente.material.estado != EstadoMaterial.ACTIVO:
                    raise ReglaDeNegocioError(formatear(mensajes.HU09_MATERIAL_INACTIVO, NombreMaterial=componente.material.nombre))
            ticket = f"tck-{await self._formulas.siguiente_ticket():03d}"
            await patentes.solicitar_evaluacion(
                {
                    "formulaId": formula.id_formula,
                    "ticketEvaluacionId": ticket,
                    "nombre": formula.nombre,
                    "aplicacionTecnica": formula.aplicacion_tecnica,
                    "componentes": [
                        {
                            "materialId": c.id_material,
                            "nombre": c.material.nombre,
                            "cantidad": c.cantidad,
                            "unidadMedida": c.material.unidad_medida,
                        }
                        for c in formula.componentes
                    ],
                }
            )
            formula.estado = EstadoFormula.EVALUANDO_PATENTE.value
            formula.ticket_evaluacion_id = ticket
            formula.fecha_actualizacion = ahora()
            self._auditar(EVALUAR, RECURSO, identificador, 202, {"ticketEvaluacionId": ticket})
            await self._uow.commit()
        return formula.id_formula, ticket

    @operacion_de_negocio(REGISTRAR_DICTAMEN, RECURSO, mensaje_error_bd=mensajes.HU10_C7, parametro_id="identificador")
    async def registrar_dictamen(self, identificador: str, dictamen: DictamenPatente) -> Resultado[Formula]:
        async with self._uow:
            formula = await self._buscar_para_actualizar(identificador, formatear(mensajes.HU10_C5, id_formula=identificador))
            dictamen.validar_tramite(formula.estado, formula.ticket_evaluacion_id)
            formula.estado = dictamen.estado_final.value
            formula.dictamen_legal = dictamen.a_datos()
            formula.fecha_actualizacion = ahora()
            self._auditar(REGISTRAR_DICTAMEN, RECURSO, identificador, 200, dictamen.a_datos())
            await self._uow.commit()
        return Resultado(formula, dictamen.mensaje)

    async def _buscar_para_actualizar(self, identificador: str, mensaje: str) -> Formula:
        formula = await self._formulas.obtener_para_actualizar(identificador)
        if formula is None:
            raise RecursoNoEncontradoError(mensaje)
        return formula


def _nombre_ya_registrado(nombre: str) -> ConflictoError:
    return ConflictoError(formatear(mensajes.HU05_C6_1, NombreIngresado=nombre))
