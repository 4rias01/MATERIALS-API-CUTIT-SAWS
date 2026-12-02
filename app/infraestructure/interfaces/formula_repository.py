"""Contrato de persistencia de fórmulas."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime

from app.infraestructure.models import Formula


@dataclass(frozen=True, slots=True)
class FiltrosFormula:
    """Filtros combinables del listado de fórmulas (HU-06 c1).

    Los rangos de fechas son semiabiertos: ``desde <= fecha < hasta``.
    """

    texto: str | None = None  # coincidencia parcial en el código o el nombre, sin distinguir mayúsculas
    estado: str | None = None
    registro_desde: datetime | None = None
    registro_hasta: datetime | None = None
    actualizacion_desde: datetime | None = None
    actualizacion_hasta: datetime | None = None
    materiales: tuple[str, ...] = ()  # la fórmula debe contenerlos todos


class IFormulaRepository(ABC):
    @abstractmethod
    async def existe_nombre(self, nombre: str, excluir_id: str | None = None) -> bool:
        """Nombre registrado en otra fórmula, sin distinguir mayúsculas."""

    @abstractmethod
    async def siguiente_numero(self) -> int:
        """Consecutivo del código form-NNN."""

    @abstractmethod
    async def agregar(self, formula: Formula) -> None:
        """Agrega la fórmula y sus componentes dentro de la transacción."""

    @abstractmethod
    async def obtener_por_id(self, identificador: str) -> Formula | None:
        """Lee la fórmula y sus componentes para mostrar sus datos actuales."""

    @abstractmethod
    async def obtener_para_actualizar(self, identificador: str) -> Formula | None:
        """Lee la fórmula y sus componentes y bloquea la fila hasta cerrar la transacción."""

    @abstractmethod
    async def siguiente_ticket(self) -> int:
        """Consecutivo del ticket de evaluación."""

    @abstractmethod
    async def listar_aprobadas(self, pagina: int, tamano: int) -> tuple[list[Formula], int]:
        """Página de fórmulas con componentes y total de aprobadas en la misma lectura."""

    @abstractmethod
    async def listar(self, filtros: FiltrosFormula, offset: int, limite: int) -> tuple[list[Formula], int]:
        """Página de fórmulas (sin componentes), de la última actualizada a la más antigua, y el
        total de coincidencias antes de paginar, leídos de la misma instantánea (HU-06 c2)."""
