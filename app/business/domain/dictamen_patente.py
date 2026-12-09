"""Contrato y reglas del dictamen legal recibido de Patentes (HU-10).

Hay dos formas de dictamen:

- Con ``ticketEvaluacionId``: responde a la evaluación que pedimos en HU-09. La fórmula debe estar
  en EVALUANDO_PATENTE con ese ticket y pasa a APROBADA o RECHAZADA_POR_INFRACCION.
- Sin ticket: lo envía el barrido automático de Patent Sweep cuando encuentra un conflicto con una
  patente nueva en una fórmula ya aprobada. Solo admite ``INFRACCION`` y pasa la fórmula de APROBADA
  a RECHAZADA_POR_INFRACCION. Si la fórmula ya está rechazada, se suman las patentes nuevas (el
  barrido puede reportar cada conflicto por separado o reintentar).
"""

import re
from dataclasses import dataclass
from typing import Any

from app.business.domain import mensajes
from app.business.domain.enums import EstadoFormula
from app.core.exceptions import ConflictoError, SolicitudInvalidaError


@dataclass(frozen=True, slots=True)
class PatenteEnConflicto:
    conflicto_id: str
    titulo: str

    def __post_init__(self) -> None:
        if (
            not re.fullmatch(r"[0-9]{6}", self.conflicto_id)
            or not 1 <= len(self.titulo) <= 60
            or not self.titulo.strip()
            or not all(c.isalnum() or c == " " for c in self.titulo)
        ):
            raise SolicitudInvalidaError(mensajes.HU10_C4_5)


@dataclass(frozen=True, slots=True)
class DictamenPatente:
    ticket_evaluacion_id: str | None
    resultado: str
    patentes_en_conflicto: tuple[PatenteEnConflicto, ...]
    origen: str | None = None
    mensaje_origen: str | None = None

    def __post_init__(self) -> None:
        if self.ticket_evaluacion_id is not None:
            if not self.ticket_evaluacion_id.strip():
                raise SolicitudInvalidaError(mensajes.HU10_C4_1)
            if not re.fullmatch(r"tck-[0-9]{3,}", self.ticket_evaluacion_id):
                raise SolicitudInvalidaError(mensajes.HU10_TICKET_INVALIDO)
        if self.resultado not in ("SIN_INFRACCION", "INFRACCION"):
            raise SolicitudInvalidaError(mensajes.HU10_C4_2)
        # Solo el barrido puede omitir el ticket, y el barrido solo reporta infracciones.
        if self.ticket_evaluacion_id is None and self.resultado != "INFRACCION":
            raise SolicitudInvalidaError(mensajes.HU10_C4_1)
        if self.resultado == "SIN_INFRACCION" and self.patentes_en_conflicto:
            raise SolicitudInvalidaError(mensajes.HU10_C4_4)
        if self.resultado == "INFRACCION" and not self.patentes_en_conflicto:
            raise SolicitudInvalidaError(mensajes.HU10_C4_3)
        if len(self.patentes_en_conflicto) > 50:
            raise SolicitudInvalidaError(mensajes.HU10_C4_6)

    @property
    def es_de_barrido(self) -> bool:
        return self.ticket_evaluacion_id is None

    def validar_tramite(self, estado: str, ticket_activo: str | None) -> None:
        if self.es_de_barrido:
            if estado not in (EstadoFormula.APROBADA, EstadoFormula.RECHAZADA_POR_INFRACCION):
                raise ConflictoError(mensajes.HU10_BARRIDO_ESTADO)
            return
        if estado != EstadoFormula.EVALUANDO_PATENTE:
            raise ConflictoError(mensajes.HU10_C6_1)
        if self.ticket_evaluacion_id != ticket_activo:
            raise ConflictoError(mensajes.HU10_C6_2)

    @property
    def estado_final(self) -> EstadoFormula:
        return EstadoFormula.APROBADA if self.resultado == "SIN_INFRACCION" else EstadoFormula.RECHAZADA_POR_INFRACCION

    @property
    def mensaje(self) -> str:
        return mensajes.HU10_C1 if self.resultado == "SIN_INFRACCION" else mensajes.HU10_C2

    def a_datos(self) -> dict[str, Any]:
        datos: dict[str, Any] = {
            "ticketEvaluacionId": self.ticket_evaluacion_id,
            "resultado": self.resultado,
            "patentesEnConflicto": [{"conflictoId": p.conflicto_id, "titulo": p.titulo} for p in self.patentes_en_conflicto],
        }
        if self.origen is not None:
            datos["origen"] = self.origen
        if self.mensaje_origen is not None:
            datos["mensaje"] = self.mensaje_origen
        return datos

    def a_datos_sobre(self, estado: str, anterior: dict[str, Any] | None) -> dict[str, Any]:
        """Dictamen a guardar. Un barrido sobre una fórmula ya rechazada conserva el dictamen
        anterior y le suma las patentes que aún no tenía (sin duplicar por ``conflictoId``)."""
        datos = self.a_datos()
        if not (self.es_de_barrido and estado == EstadoFormula.RECHAZADA_POR_INFRACCION and anterior):
            return datos
        previas = list(anterior.get("patentesEnConflicto", []))
        conocidas = {p["conflictoId"] for p in previas}
        nuevas = [p for p in datos["patentesEnConflicto"] if p["conflictoId"] not in conocidas]
        return {**anterior, "patentesEnConflicto": previas + nuevas}
