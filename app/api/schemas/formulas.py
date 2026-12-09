"""Contratos de consulta, registro y transiciones de estado de fórmulas."""

import re
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Annotated, Any, ClassVar, Literal, Self

from pydantic import Field, StringConstraints, ValidationInfo, WithJsonSchema, field_validator, model_validator
from pydantic_core import ErrorDetails

from app.api.schemas.comun import DecimalEntrada, DecimalSalida, EsquemaEntrada, EsquemaSalida, error_de_negocio
from app.business.domain import mensajes
from app.business.domain.dictamen_patente import DictamenPatente, PatenteEnConflicto
from app.business.domain.enums import EstadoFormula, UnidadMedida
from app.business.domain.errores import Motivo, ValorInvalidoError
from app.business.domain.formulas import AplicacionTecnica, Cantidad, ComponenteFormula, NombreFormula, validar_componentes
from app.business.services.comandos import RegistrarFormulaComando
from app.core.exceptions import SolicitudInvalidaError
from app.infraestructure.interfaces.formula_repository import FiltrosFormula


class ComponenteCrearSolicitud(EsquemaEntrada):
    material_id: str = Field(pattern=r"^mat-[0-9]{3,}$", examples=["mat-001"])
    cantidad: DecimalEntrada = Field(description="Mayor que 0, máximo 6 enteros y 3 decimales; entera para und.")

    @classmethod
    def mensaje_para_error(cls, error: ErrorDetails, datos: Any) -> str | None:
        campo = error["loc"][0] if error["loc"] else ""
        if campo == "unidadMedida":
            return mensajes.HU05_C9_4
        if campo == "cantidad" and isinstance(datos, dict):
            plantilla = mensajes.HU05_C2_4 if error["type"] == "missing" or datos.get("cantidad") is None else mensajes.HU05_C3_1
            return mensajes.formatear(plantilla, IDMaterial=datos.get("materialId", ""), Cantidad=datos.get("cantidad"))
        return None

    @field_validator("cantidad", mode="before")
    @classmethod
    def _validar_cantidad(cls, valor: Any, info: ValidationInfo) -> Decimal:
        material_id = info.data.get("material_id", "")
        if valor is None:
            raise error_de_negocio(mensajes.formatear(mensajes.HU05_C2_4, IDMaterial=material_id))
        # Si falla el ID, Pydantic conserva primero ese error.
        if not material_id:
            return valor
        try:
            return ComponenteFormula(material_id, valor).cantidad
        except SolicitudInvalidaError as exc:
            raise error_de_negocio(exc.mensaje) from None


def _mensaje_campo_omitido(datos: dict[str, Any]) -> str | None:
    """Mensaje del primer campo obligatorio omitido (c2), o None si están todos."""

    def omitido(valor: Any) -> bool:
        return valor is None or (isinstance(valor, str) and not valor.strip())

    if omitido(datos.get("nombre")):
        return mensajes.HU05_C2_1
    if omitido(datos.get("aplicacionTecnica")):
        return mensajes.HU05_C2_2
    componentes = datos.get("componentes")
    if componentes is None or (isinstance(componentes, list) and len(componentes) < 2):
        return mensajes.HU05_C2_3
    if isinstance(componentes, list):
        for linea in componentes:
            # Sin un ID no se puede armar el mensaje 2.4: lo rechaza la validación de la línea.
            if isinstance(linea, dict) and linea.get("cantidad") is None:
                material_id = linea.get("materialId")
                if isinstance(material_id, str) and material_id:
                    return mensajes.formatear(mensajes.HU05_C2_4, IDMaterial=material_id)
    return None


class FormulaCrearSolicitud(EsquemaEntrada):
    nombre: str = Field(description="Texto alfabético, máximo 80 caracteres.", examples=["Mezcla de corte"])
    aplicacion_tecnica: str = Field(description="Texto alfanumérico, máximo 200 caracteres.", examples=["Corte de acero 1045"])
    componentes: list[ComponenteCrearSolicitud] = Field(description="Mínimo dos materiales distintos del catálogo.")

    @classmethod
    def mensaje_para_error(cls, error: ErrorDetails, datos: Any) -> str | None:
        campo = error["loc"][0] if error["loc"] else ""
        return mensajes.HU05_C9_1_B if campo == "nombre" else None

    @model_validator(mode="before")
    @classmethod
    def _validar_campos_obligatorios(cls, datos: Any) -> Any:
        """c3 y c9 solo aplican si el registro tiene los campos obligatorios: c2 va primero."""
        mensaje = _mensaje_campo_omitido(datos) if isinstance(datos, dict) else None
        if mensaje is not None:
            raise error_de_negocio(mensaje)
        return datos

    @field_validator("nombre")
    @classmethod
    def _validar_nombre(cls, valor: str) -> str:
        try:
            return NombreFormula.crear(valor).valor
        except SolicitudInvalidaError as exc:
            raise error_de_negocio(exc.mensaje) from None

    @field_validator("aplicacion_tecnica")
    @classmethod
    def _validar_aplicacion(cls, valor: str) -> str:
        try:
            return AplicacionTecnica(valor).valor
        except SolicitudInvalidaError as exc:
            raise error_de_negocio(exc.mensaje) from None

    @field_validator("componentes")
    @classmethod
    def _validar_componentes(cls, valor: list[ComponenteCrearSolicitud]) -> list[ComponenteCrearSolicitud]:
        try:
            validar_componentes(tuple(ComponenteFormula(c.material_id, c.cantidad) for c in valor))
        except SolicitudInvalidaError as exc:
            raise error_de_negocio(exc.mensaje) from None
        return valor

    def a_comando(self) -> RegistrarFormulaComando:
        return RegistrarFormulaComando(
            self.nombre, self.aplicacion_tecnica, tuple(ComponenteFormula(c.material_id, c.cantidad) for c in self.componentes)
        )


class ComponenteActualizarSolicitud(EsquemaEntrada):
    material_id: str = Field(pattern=r"^mat-[0-9]{3,6}$", examples=["mat-001"])
    cantidad: DecimalEntrada = Field(description="Mayor que 0, máximo 6 enteros y 3 decimales. Entera para und.")

    @classmethod
    def mensaje_para_error(cls, error: ErrorDetails, datos: Any) -> str | None:
        if error["loc"] == ("cantidad",) and isinstance(datos, dict):
            return mensajes.formatear(mensajes.HU07_CANTIDAD_INVALIDA, IDMaterial=datos.get("materialId", ""))
        return None

    @field_validator("cantidad", mode="before")
    @classmethod
    def _validar_cantidad(cls, valor: Any, info: ValidationInfo) -> Decimal:
        try:
            return Cantidad(valor).valor
        except ValorInvalidoError as exc:
            plantilla = mensajes.HU07_DIGITOS_CANTIDAD if exc.motivo == Motivo.DEMASIADOS_DIGITOS else mensajes.HU07_CANTIDAD_INVALIDA
            raise error_de_negocio(mensajes.formatear(plantilla, IDMaterial=info.data.get("material_id", ""))) from None


class FormulaActualizarSolicitud(EsquemaEntrada):
    nombre: str = Field(max_length=80)
    aplicacion_tecnica: str = Field(max_length=200)
    componentes: list[ComponenteActualizarSolicitud] = Field(min_length=2)

    mensajes_error: ClassVar = {
        ("nombre", "string_too_long"): mensajes.HU07_LONGITUD_NOMBRE,
        ("nombre", "*"): mensajes.HU07_FORMATO_NOMBRE,
        ("aplicacionTecnica", "string_too_long"): mensajes.HU07_LONGITUD_APLICACION,
    }

    @model_validator(mode="before")
    @classmethod
    def _validar_campos(cls, datos: Any) -> Any:
        if not isinstance(datos, dict):
            return datos
        componentes = datos.get("componentes")
        solo_lectura = {
            "codigo", "formulaId", "version", "estado", "fechaRegistro", "fechaUltimaActualizacion", "unidadMedida",
        }
        if solo_lectura.intersection(datos) or (
            isinstance(componentes, list)
            and any(isinstance(linea, dict) and "unidadMedida" in linea for linea in componentes)
        ):
            raise error_de_negocio(mensajes.HU07_SOLO_LECTURA)
        for campo, mensaje in (
            ("nombre", mensajes.HU07_NOMBRE_OBLIGATORIO),
            ("aplicacionTecnica", mensajes.HU07_APLICACION_OBLIGATORIA),
        ):
            valor = datos.get(campo)
            if valor is None or (isinstance(valor, str) and not valor.strip()):
                raise error_de_negocio(mensaje)
        if componentes is None or (isinstance(componentes, list) and len(componentes) < 2):
            raise error_de_negocio(mensajes.HU07_MINIMO_COMPONENTES)
        return datos

    @field_validator("nombre", "aplicacion_tecnica")
    @classmethod
    def _validar_texto(cls, valor: str, info: ValidationInfo) -> str:
        try:
            if info.field_name == "nombre":
                return NombreFormula.crear(valor).valor
            return AplicacionTecnica(valor).valor
        except SolicitudInvalidaError as exc:
            mensaje = mensajes.HU07_FORMATO_NOMBRE if info.field_name == "nombre" else exc.mensaje
            raise error_de_negocio(mensaje) from None

    @field_validator("componentes")
    @classmethod
    def _validar_componentes(cls, componentes: list[ComponenteActualizarSolicitud]) -> list[ComponenteActualizarSolicitud]:
        vistos: set[str] = set()
        for componente in componentes:
            if componente.material_id in vistos:
                raise error_de_negocio(mensajes.formatear(mensajes.HU07_MATERIAL_REPETIDO, IDMaterial=componente.material_id))
            vistos.add(componente.material_id)
        return componentes

    def a_comando(self) -> RegistrarFormulaComando:
        return RegistrarFormulaComando(
            self.nombre, self.aplicacion_tecnica, tuple(ComponenteFormula(c.material_id, c.cantidad) for c in self.componentes)
        )


class FormulaEstadoRespuesta(EsquemaSalida):
    formula_id: str
    estado: EstadoFormula
    mensaje: str


class EvaluacionPatenteRespuesta(FormulaEstadoRespuesta):
    ticket_evaluacion_id: str


class DictamenPatenteRespuesta(FormulaEstadoRespuesta):
    ticket_evaluacion_id: str | None


class PatenteEnConflictoSolicitud(EsquemaEntrada):
    conflicto_id: str = Field(strict=True, pattern=r"^[0-9]{6}$")
    titulo: str = Field(strict=True, min_length=1, max_length=60)

    @classmethod
    def mensaje_para_error(cls, error: ErrorDetails, datos: Any) -> str | None:
        return mensajes.HU10_C4_5

    @model_validator(mode="after")
    def validar_patente(self) -> Self:
        try:
            PatenteEnConflicto(self.conflicto_id, self.titulo)
        except SolicitudInvalidaError as exc:
            raise error_de_negocio(exc.mensaje) from None
        return self


class DictamenPatenteSolicitud(EsquemaEntrada):
    """Sin ``ticketEvaluacionId`` es un dictamen del barrido automático de Patent Sweep: solo
    ``INFRACCION`` y sobre una fórmula APROBADA. ``origen`` y ``mensaje`` son informativos."""

    ticket_evaluacion_id: str | None = Field(default=None, strict=True, pattern=r"^tck-[0-9]{3,}$")
    resultado: Literal["SIN_INFRACCION", "INFRACCION"]
    patentes_en_conflicto: list[PatenteEnConflictoSolicitud] = Field(strict=True, max_length=50)
    origen: str | None = Field(default=None, max_length=50, examples=["BARRIDO_AUTOMATICO"])
    mensaje: str | None = Field(default=None, max_length=500)

    @classmethod
    def mensaje_para_error(cls, error: ErrorDetails, datos: Any) -> str | None:
        campo = error["loc"][0] if error["loc"] else ""
        if campo == "ticketEvaluacionId":
            valor = datos.get("ticketEvaluacionId") if isinstance(datos, dict) else None
            return mensajes.HU10_C4_1 if valor is None or (isinstance(valor, str) and not valor.strip()) else mensajes.HU10_TICKET_INVALIDO
        if campo == "resultado":
            return mensajes.HU10_C4_2
        if campo == "patentesEnConflicto":
            if error["type"] == "too_long":
                return mensajes.HU10_C4_6
            return mensajes.HU10_C4_5 if len(error["loc"]) > 1 else mensajes.HU10_C4_7
        return None

    @model_validator(mode="after")
    def validar_dictamen(self) -> Self:
        try:
            self.a_dictamen()
        except SolicitudInvalidaError as exc:
            raise error_de_negocio(exc.mensaje) from None
        return self

    def a_dictamen(self) -> DictamenPatente:
        return DictamenPatente(
            self.ticket_evaluacion_id,
            self.resultado,
            tuple(PatenteEnConflicto(p.conflicto_id, p.titulo) for p in self.patentes_en_conflicto),
            self.origen,
            self.mensaje,
        )


class ComponenteRegistradoRespuesta(EsquemaSalida):
    sku: str
    nombre: str
    cantidad: DecimalSalida
    unidad_medida: UnidadMedida


class FichaFormulaBase(EsquemaSalida):
    """Campos comunes de la ficha técnica de una fórmula."""

    formula_id: str = Field(examples=["form-001"])
    nombre: str
    aplicacion_tecnica: str
    version: int
    estado: EstadoFormula
    fecha_registro: datetime
    fecha_ultima_actualizacion: datetime
    componentes: list[ComponenteRegistradoRespuesta]

    @staticmethod
    def _datos_ficha(formula: Any, *, ordenar_componentes: bool) -> dict[str, Any]:
        componentes = formula.componentes
        if ordenar_componentes:
            componentes = sorted(componentes, key=lambda c: (len(c.id_material), c.id_material))
        return {
            "formula_id": formula.id_formula,
            "nombre": formula.nombre,
            "aplicacion_tecnica": formula.aplicacion_tecnica,
            "version": formula.version,
            "estado": EstadoFormula(formula.estado),
            "fecha_registro": formula.fecha_registro.astimezone(UTC),
            "fecha_ultima_actualizacion": formula.fecha_actualizacion.astimezone(UTC),
            "componentes": [
                ComponenteRegistradoRespuesta(
                    sku=c.material.sku,
                    nombre=c.material.nombre,
                    cantidad=c.cantidad,
                    unidad_medida=UnidadMedida(c.material.unidad_medida),
                )
                for c in componentes
            ],
        }


class FormulaRegistradaRespuesta(FichaFormulaBase):
    """Ficha técnica devuelta después de registrar o modificar una fórmula."""

    mensaje: str

    @classmethod
    def con_mensaje(cls, formula: Any, mensaje: str, *, ordenar_componentes: bool = False) -> Self:
        return cls(**cls._datos_ficha(formula, ordenar_componentes=ordenar_componentes), mensaje=mensaje)


class ConsultaAprobadas(EsquemaEntrada):
    pagina: int = Field(default=1, ge=1)
    tamano_pagina: int = Field(default=50, ge=1, le=100)
    mensajes_error: ClassVar = {
        ("pagina", "*"): mensajes.HU11_PAGINA,
        ("tamanoPagina", "*"): mensajes.HU11_TAMANO,
    }

    @field_validator("pagina", "tamano_pagina", mode="before")
    @classmethod
    def validar_entero(cls, valor: Any) -> Any:
        if isinstance(valor, str) and not valor.removeprefix("+").isdecimal():
            raise ValueError("Se esperaba un entero")
        return valor


class ComponenteAprobado(ComponenteRegistradoRespuesta):
    material_id: str


class ComponenteEdicion(ComponenteRegistradoRespuesta):
    material_id: str


class FormulaEdicionRespuesta(EsquemaSalida):
    formula_id: str
    nombre: str
    aplicacion_tecnica: str
    estado: EstadoFormula
    componentes: list[ComponenteEdicion]

    @classmethod
    def desde_formula(cls, formula: Any) -> Self:
        return cls(
            formula_id=formula.id_formula,
            nombre=formula.nombre,
            aplicacion_tecnica=formula.aplicacion_tecnica,
            estado=EstadoFormula(formula.estado),
            componentes=[
                ComponenteEdicion(
                    material_id=c.id_material, sku=c.material.sku, nombre=c.material.nombre,
                    cantidad=c.cantidad, unidad_medida=UnidadMedida(c.material.unidad_medida),
                )
                for c in formula.componentes
            ],
        )


class FormulaAprobada(EsquemaSalida):
    formula_id: str
    nombre: str
    aplicacion_tecnica: str
    version: int
    estado: Literal["APROBADA"]
    fecha_ultima_actualizacion: datetime
    componentes: list[ComponenteAprobado]

    @classmethod
    def desde_formula(cls, formula: Any) -> Self:
        return cls(
            formula_id=formula.id_formula,
            nombre=formula.nombre,
            aplicacion_tecnica=formula.aplicacion_tecnica,
            version=formula.version,
            estado=formula.estado,
            fecha_ultima_actualizacion=formula.fecha_actualizacion.astimezone(UTC),
            componentes=[
                ComponenteAprobado(
                    material_id=c.id_material, sku=c.material.sku, nombre=c.material.nombre,
                    cantidad=c.cantidad, unidad_medida=UnidadMedida(c.material.unidad_medida),
                )
                for c in sorted(formula.componentes, key=lambda c: c.id_material)
            ],
        )


# ---------------------------------------------------------------------------------------
# HU-06 · Consultar fórmulas
# ---------------------------------------------------------------------------------------

# Buscar: alfanumérico (c1). Admite el guion para buscar por código, p. ej. "form-001".
_TEXTO_BUSQUEDA = re.compile(r"[A-Za-zÁÉÍÓÚÜáéíóúüÑñ0-9 \-]+")
_FORMATO_FECHA = re.compile(r"[0-9]{2}/[0-9]{2}/[0-9]{4}")
# Nombre de cada filtro de fecha en los mensajes 5.2 y 5.3 (los del criterio 1).
_FILTROS_FECHA = {
    "fechaRegistroDesde": "Fecha de registro desde",
    "fechaRegistroHasta": "Fecha de registro hasta",
    "fechaUltimaActualizacionDesde": "Fecha de última actualización desde",
    "fechaUltimaActualizacionHasta": "Fecha de última actualización hasta",
}
FechaConsulta = Annotated[
    date | None,
    WithJsonSchema({"type": "string", "pattern": r"^[0-9]{2}/[0-9]{2}/[0-9]{4}$", "examples": ["01/12/2026"]}),
]


def _inicio_del_dia(dia: date) -> datetime:
    return datetime.combine(dia, time.min, tzinfo=UTC)


def _fin_del_dia(dia: date) -> datetime | None:
    """Límite superior exclusivo: el inicio del día siguiente (None si no existe)."""
    return None if dia == date.max else _inicio_del_dia(dia + timedelta(days=1))


class ConsultaFormulas(EsquemaEntrada):
    """Parámetros de GET /formulas (HU-06 c1). Se validan antes de consultar la BD (c5).

    Las fechas se interpretan en UTC, igual que las que devuelve la API, y ambos extremos
    de cada rango se incluyen.
    """

    buscar: str | None = Field(
        default=None, max_length=80, description="Coincidencia parcial en el código o el nombre, sin distinguir mayúsculas."
    )
    estado: EstadoFormula | None = None
    fecha_registro_desde: FechaConsulta = None
    fecha_registro_hasta: FechaConsulta = None
    fecha_ultima_actualizacion_desde: FechaConsulta = None
    fecha_ultima_actualizacion_hasta: FechaConsulta = None
    materiales: list[Annotated[str, StringConstraints(pattern=r"^mat-[0-9]{3,}$")]] = Field(
        default_factory=list,
        max_length=50,
        description="IDs de materiales (repetir el parámetro): devuelve las fórmulas que los contienen todos.",
    )
    pagina: int = Field(default=1, ge=1)

    @classmethod
    def mensaje_para_error(cls, error: ErrorDetails, datos: Any) -> str:
        campo = str(error["loc"][0]) if error["loc"] else "consulta"
        if campo == "buscar" and error["type"] == "string_too_long":
            return mensajes.HU06_C5_5
        if campo == "estado":
            return mensajes.formatear(mensajes.HU06_C5_4, Estado=error.get("input", ""))
        if campo in _FILTROS_FECHA:
            return mensajes.formatear(mensajes.HU06_C5_2, NombreFiltro=_FILTROS_FECHA[campo])
        return mensajes.formatear(mensajes.HU06_C5_1, NombreParametro=campo)

    @field_validator("buscar")
    @classmethod
    def _validar_texto(cls, valor: str | None) -> str | None:
        texto = (valor or "").strip()
        if not texto:
            return None
        if not _TEXTO_BUSQUEDA.fullmatch(texto):
            raise error_de_negocio(mensajes.formatear(mensajes.HU06_C5_1, NombreParametro="buscar"))
        return texto

    @field_validator(
        "fecha_registro_desde",
        "fecha_registro_hasta",
        "fecha_ultima_actualizacion_desde",
        "fecha_ultima_actualizacion_hasta",
        mode="before",
    )
    @classmethod
    def _validar_fecha(cls, valor: Any) -> date | None:
        if valor is None:
            return None
        if not isinstance(valor, str) or not _FORMATO_FECHA.fullmatch(valor):
            raise ValueError("Se esperaba una fecha DD/MM/AAAA")
        return datetime.strptime(valor, "%d/%m/%Y").date()  # ValueError si la fecha no existe (31/02/2026)

    @field_validator("pagina", mode="before")
    @classmethod
    def _validar_pagina(cls, valor: Any) -> Any:
        if isinstance(valor, str) and not valor.removeprefix("+").isdecimal():
            raise ValueError("Se esperaba un entero")
        return valor

    @model_validator(mode="after")
    def _validar_rangos(self) -> Self:
        for filtro, desde, hasta in (
            ("Fecha de registro", self.fecha_registro_desde, self.fecha_registro_hasta),
            ("Fecha de última actualización", self.fecha_ultima_actualizacion_desde, self.fecha_ultima_actualizacion_hasta),
        ):
            if desde is not None and hasta is not None and desde > hasta:
                raise error_de_negocio(mensajes.formatear(mensajes.HU06_C5_3, NombreFiltro=filtro))
        return self

    def a_filtros(self) -> FiltrosFormula:
        def inicio(dia: date | None) -> datetime | None:
            return None if dia is None else _inicio_del_dia(dia)

        def fin(dia: date | None) -> datetime | None:
            return None if dia is None else _fin_del_dia(dia)

        return FiltrosFormula(
            texto=self.buscar,
            estado=self.estado.value if self.estado else None,
            registro_desde=inicio(self.fecha_registro_desde),
            registro_hasta=fin(self.fecha_registro_hasta),
            actualizacion_desde=inicio(self.fecha_ultima_actualizacion_desde),
            actualizacion_hasta=fin(self.fecha_ultima_actualizacion_hasta),
            materiales=tuple(self.materiales),
        )


class FormulaResumen(EsquemaSalida):
    """Columnas del listado (c2)."""

    formula_id: str = Field(examples=["form-001"])
    nombre: str
    aplicacion_tecnica: str
    estado: EstadoFormula
    fecha_ultima_actualizacion: datetime

    @classmethod
    def desde_formula(cls, formula: Any) -> Self:
        return cls(
            formula_id=formula.id_formula,
            nombre=formula.nombre,
            aplicacion_tecnica=formula.aplicacion_tecnica,
            estado=EstadoFormula(formula.estado),
            fecha_ultima_actualizacion=formula.fecha_actualizacion.astimezone(UTC),
        )


class ListaFormulas(EsquemaSalida):
    pagina: int
    tamano_pagina: int
    total_registros: int
    total_paginas: int
    formulas: list[FormulaResumen]
    mensaje: str | None = None


class PatenteEnConflictoRespuesta(EsquemaSalida):
    conflicto_id: str = Field(examples=["001234"])
    titulo: str


class FichaFormula(FichaFormulaBase):
    """Ficha técnica de GET /formulas/{id} (c3). Con las patentes en conflicto solo si la
    fórmula está en RECHAZADA_POR_INFRACCION (c4)."""

    patentes_en_conflicto: list[PatenteEnConflictoRespuesta] | None = None

    @classmethod
    def desde_formula(cls, formula: Any) -> Self:
        patentes = None
        if formula.estado == EstadoFormula.RECHAZADA_POR_INFRACCION:
            dictamen = formula.dictamen_legal or {}
            patentes = [
                PatenteEnConflictoRespuesta(conflicto_id=p["conflictoId"], titulo=p["titulo"])
                for p in dictamen.get("patentesEnConflicto", [])
            ]
        return cls(
            **cls._datos_ficha(formula, ordenar_componentes=True),
            patentes_en_conflicto=patentes,
        )


class ListaFormulasAprobadas(EsquemaSalida):
    pagina: int
    tamano_pagina: int
    total_registros: int
    total_paginas: int
    formulas: list[FormulaAprobada]
    mensaje: str | None = None
