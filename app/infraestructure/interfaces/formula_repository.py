"""Contrato de persistencia y consulta de fórmulas."""

from abc import ABC, abstractmethod

from app.infraestructure.models import Formula


class IFormulaRepository(ABC):
    @abstractmethod
    async def existe_nombre(self, nombre: str) -> bool:
        """Nombre registrado, sin distinguir mayúsculas."""

    @abstractmethod
    async def siguiente_numero(self) -> int:
        """Consecutivo del código form-NNN."""

    @abstractmethod
    async def agregar(self, formula: Formula) -> None:
        """Agrega la fórmula y sus componentes dentro de la transacción."""

    @abstractmethod
    async def listar_aprobadas(self, pagina: int, tamano: int) -> tuple[list[Formula], int]:
        """Página de fórmulas con componentes y total de aprobadas en la misma lectura."""
