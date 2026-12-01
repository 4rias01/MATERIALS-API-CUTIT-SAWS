"""Persistencia del registro de fórmulas con SQLAlchemy."""

from sqlalchemy import exists, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from app.infraestructure.interfaces.formula_repository import IFormulaRepository
from app.infraestructure.models import SECUENCIA_FORMULA, Formula, FormulaComponente
from app.infraestructure.models.base import SECUENCIA_TICKET


class FormulaRepository(IFormulaRepository):
    def __init__(self, sesion: AsyncSession) -> None:
        self._sesion = sesion

    async def existe_nombre(self, nombre: str, excluir_id: str | None = None) -> bool:
        condiciones = [func.lower(Formula.nombre) == nombre.lower()]
        if excluir_id is not None:
            condiciones.append(Formula.id_formula != excluir_id)
        return bool(await self._sesion.scalar(select(exists().where(*condiciones))))

    async def siguiente_numero(self) -> int:
        return int((await self._sesion.execute(select(SECUENCIA_FORMULA.next_value()))).scalar_one())

    async def agregar(self, formula: Formula) -> None:
        self._sesion.add(formula)
        await self._sesion.flush()

    async def obtener_por_id(self, identificador: str) -> Formula | None:
        consulta = (
            select(Formula)
            .where(Formula.id_formula == identificador)
            .options(joinedload(Formula.componentes).joinedload(FormulaComponente.material))
        )
        return (await self._sesion.execute(consulta)).unique().scalar_one_or_none()

    async def obtener_para_actualizar(self, identificador: str) -> Formula | None:
        consulta = (
            select(Formula)
            .where(Formula.id_formula == identificador)
            .options(selectinload(Formula.componentes).selectinload(FormulaComponente.material))
            .with_for_update()
        )
        return await self._sesion.scalar(consulta)

    async def siguiente_ticket(self) -> int:
        return int((await self._sesion.execute(select(SECUENCIA_TICKET.next_value()))).scalar_one())

    async def listar_aprobadas(self, pagina: int, tamano: int) -> tuple[list[Formula], int]:
        # Un cambio de estado concurrente no debe desajustar el total y la página.
        await self._sesion.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        aprobada = Formula.estado == "APROBADA"
        total = int((await self._sesion.execute(select(func.count()).select_from(Formula).where(aprobada))).scalar_one())
        inicio = (pagina - 1) * tamano
        if inicio >= total:
            return [], total
        consulta = (
            select(Formula)
            .where(aprobada)
            .order_by(Formula.id_formula)
            .offset(inicio)
            .limit(tamano)
            .options(joinedload(Formula.componentes).joinedload(FormulaComponente.material))
        )
        filas = await self._sesion.scalars(consulta)
        return list(filas.unique()), total
