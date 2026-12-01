"""Contrato de persistencia para registrar fórmulas (HU-05)."""

from abc import ABC, abstractmethod

from app.infraestructure.models import Formula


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
