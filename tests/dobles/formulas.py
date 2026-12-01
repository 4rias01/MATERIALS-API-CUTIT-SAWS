"""Repositorio en memoria para las pruebas de aceptación de HU-05."""

from app.infraestructure.interfaces import IFormulaRepository
from app.infraestructure.models import Formula


class FormulaRepositoryFalso(IFormulaRepository):
    """No simula rollback; las pruebas de integración comprueban la atomicidad real."""

    def __init__(self) -> None:
        self.formulas: dict[str, Formula] = {}
        self._secuencia = 0
        self._secuencia_ticket = 0

    async def existe_nombre(self, nombre: str, excluir_id: str | None = None) -> bool:
        return any(f.id_formula != excluir_id and f.nombre.lower() == nombre.lower() for f in self.formulas.values())

    async def siguiente_numero(self) -> int:
        self._secuencia += 1
        return self._secuencia

    async def agregar(self, formula: Formula) -> None:
        self.formulas[formula.id_formula] = formula

    async def obtener_por_id(self, identificador: str) -> Formula | None:
        return self.formulas.get(identificador)

    async def obtener_para_actualizar(self, identificador: str) -> Formula | None:
        return self.formulas.get(identificador)

    async def siguiente_ticket(self) -> int:
        self._secuencia_ticket += 1
        return self._secuencia_ticket

    async def listar_aprobadas(self, pagina: int, tamano: int) -> tuple[list[Formula], int]:
        aprobadas = [f for _, f in sorted(self.formulas.items()) if f.estado == "APROBADA"]
        inicio = (pagina - 1) * tamano
        return aprobadas[inicio:inicio + tamano], len(aprobadas)
