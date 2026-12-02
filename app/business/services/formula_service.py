"""Consulta (HU-06), registro (HU-05), modificación (HU-07) y transiciones de estado de fórmulas."""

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
from app.infraestructure.interfaces.formula_repository import FiltrosFormula
from app.infraestructure.interfaces.patent_sweep_client import IPatentSweepClient
from app.infraestructure.models import Formula, FormulaComponente

TAMANO_PAGINA = 10
OPERACION_LISTAR = "LISTAR_FORMULAS"
OPERACION_CONSULTAR = "CONSULTAR_FORMULA"
OPERACION_REGISTRAR = "REGISTRAR_FORMULA"
OPERACION_ACTUALIZAR = "ACTUALIZAR_FORMULA"
OPERACION_CARGAR_EDICION = "CARGAR_EDICION_FORMULA"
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

    # --- HU-06 · Consultar fórmulas (solo lectura: no se auditan) ---------------------------

    @operacion_de_negocio(OPERACION_LISTAR, RECURSO, mensaje_error_bd=mensajes.HU06_C7, auditar=False)
    async def listar(self, filtros: FiltrosFormula, pagina: int) -> tuple[list[Formula], int]:
        """HU-06 c1, c2 y c6.1 · GET /formulas → página de 10 y total de coincidencias."""
        try:
            async with asyncio.timeout(5), self._uow:
                return await self._formulas.listar(filtros, (pagina - 1) * TAMANO_PAGINA, TAMANO_PAGINA)
        except TimeoutError as exc:
            raise ErrorBaseDatos("La consulta de fórmulas excedió el tiempo permitido") from exc

    @operacion_de_negocio(OPERACION_CONSULTAR, RECURSO, mensaje_error_bd=mensajes.HU06_C7, auditar=False)
    async def consultar(self, identificador: str) -> Formula:
        """HU-06 c3, c4 y c6.2 · GET /formulas/{id} → ficha técnica con componentes y dictamen."""
        try:
            async with asyncio.timeout(5), self._uow:
                formula = await self._formulas.obtener_por_id(identificador)
        except TimeoutError as exc:
            raise ErrorBaseDatos("La consulta de la fórmula excedió el tiempo permitido") from exc
        if formula is None:
            raise RecursoNoEncontradoError(formatear(mensajes.HU06_C6_2, ID=identificador))
        return formula

    @operacion_de_negocio(OPERACION_REGISTRAR, RECURSO, mensaje_error_bd=mensajes.HU05_C8)
    async def registrar(self, comando: RegistrarFormulaComando) -> Resultado[Formula]:
        try:
            async with self._uow:
                # Igual que en HU-07: bloquear los materiales en orden estable impide que HU-04 los
                # inhabilite mientras se registra la fórmula.
                bloqueados = {
                    id_material: await self._materiales.obtener_por_id(id_material, para_actualizar=True)
                    for id_material in sorted({c.material_id for c in comando.componentes})
                }
                materiales = [bloqueados[c.material_id] for c in comando.componentes]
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


    @operacion_de_negocio(OPERACION_CARGAR_EDICION, RECURSO, mensaje_error_bd=mensajes.HU07_ERROR_BD, auditar=False)
    async def cargar_edicion(self, identificador: str) -> Formula:
        try:
            async with asyncio.timeout(5), self._uow:
                return self._validar_edicion(await self._formulas.obtener_por_id(identificador))
        except TimeoutError as exc:
            raise ErrorBaseDatos("Se agotó el tiempo para cargar la edición de la fórmula") from exc

    @operacion_de_negocio(OPERACION_ACTUALIZAR, RECURSO, mensaje_error_bd=mensajes.HU07_ERROR_BD, parametro_id="identificador")
    async def actualizar(self, identificador: str, comando: RegistrarFormulaComando) -> Resultado[Formula]:
        try:
            async with asyncio.timeout(5), self._uow:
                formula = self._validar_edicion(await self._formulas.obtener_para_actualizar(identificador))
                # Bloquear los materiales en orden estable evita que cambien de estado durante la actualización.
                materiales = {
                    id_material: await self._materiales.obtener_por_id(id_material, para_actualizar=True)
                    for id_material in sorted(c.material_id for c in comando.componentes)
                }
                validar_materiales(
                    comando.componentes, [materiales[c.material_id] for c in comando.componentes], para_actualizacion=True,
                )
                if await self._formulas.existe_nombre(comando.nombre, excluir_id=identificador):
                    raise _nombre_ya_registrado(comando.nombre)

                actuales = {c.id_material: c for c in formula.componentes}
                componentes = []
                for dato in comando.componentes:
                    componente = actuales.get(dato.material_id)
                    if componente is None:
                        componente = FormulaComponente(id_material=dato.material_id, material=materiales[dato.material_id])
                    componente.cantidad = dato.cantidad
                    componentes.append(componente)
                formula.componentes = componentes
                formula.nombre = comando.nombre
                formula.aplicacion_tecnica = comando.aplicacion_tecnica
                formula.version += 1
                formula.estado = EstadoFormula.BORRADOR.value
                formula.fecha_actualizacion = ahora()
                self._auditar(OPERACION_ACTUALIZAR, RECURSO, identificador, 200)
                await self._uow.commit()
        except TimeoutError as exc:
            raise ErrorBaseDatos("Se agotó el tiempo para actualizar la fórmula") from exc
        except ErrorIntegridadDatos as exc:
            if exc.restriccion != "uq_formula_nombre_lower":
                raise
            raise _nombre_ya_registrado(comando.nombre) from exc
        return Resultado(formula, mensajes.HU07_EXITO)

    @staticmethod
    def _validar_edicion(formula: Formula | None) -> Formula:
        if formula is None:
            raise RecursoNoEncontradoError(mensajes.HU07_NO_ENCONTRADA)
        if formula.estado not in (EstadoFormula.BORRADOR, EstadoFormula.RECHAZADA_POR_INFRACCION):
            raise ConflictoError(mensajes.HU07_ESTADO_INVALIDO)
        return formula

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
