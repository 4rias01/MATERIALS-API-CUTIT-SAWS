"""Contrato y reglas del dictamen legal recibido de Patentes (HU-10)."""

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
    ticket_evaluacion_id: str
    resultado: str
    patentes_en_conflicto: tuple[PatenteEnConflicto, ...]

    def __post_init__(self) -> None:
        if not self.ticket_evaluacion_id.strip():
            raise SolicitudInvalidaError(mensajes.HU10_C4_1)
        if not re.fullmatch(r"tck-[0-9]{3,}", self.ticket_evaluacion_id):
            raise SolicitudInvalidaError(mensajes.HU10_TICKET_INVALIDO)
        if self.resultado not in ("SIN_INFRACCION", "INFRACCION"):
            raise SolicitudInvalidaError(mensajes.HU10_C4_2)
        if self.resultado == "SIN_INFRACCION" and self.patentes_en_conflicto:
            raise SolicitudInvalidaError(mensajes.HU10_C4_4)
        if self.resultado == "INFRACCION" and not self.patentes_en_conflicto:
            raise SolicitudInvalidaError(mensajes.HU10_C4_3)
        if len(self.patentes_en_conflicto) > 50:
            raise SolicitudInvalidaError(mensajes.HU10_C4_6)

    def validar_tramite(self, estado: str, ticket_activo: str | None) -> None:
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
        return {
            "ticketEvaluacionId": self.ticket_evaluacion_id,
            "resultado": self.resultado,
            "patentesEnConflicto": [{"conflictoId": p.conflicto_id, "titulo": p.titulo} for p in self.patentes_en_conflicto],
        }
