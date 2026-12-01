from abc import ABC, abstractmethod
from decimal import Decimal
from typing import TypedDict

from app.infraestructure.interfaces.cliente_externo import IClienteExterno


class ComponenteEvaluacion(TypedDict):
    materialId: str
    nombre: str
    cantidad: Decimal
    unidadMedida: str


class SolicitudEvaluacion(TypedDict):
    formulaId: str
    ticketEvaluacionId: str
    nombre: str
    aplicacionTecnica: str
    componentes: list[ComponenteEvaluacion]


class IPatentSweepClient(IClienteExterno, ABC):
    @abstractmethod
    async def solicitar_evaluacion(self, solicitud: SolicitudEvaluacion) -> None:
        """Envía la composición y exige confirmación de recepción (HTTP 202)."""
