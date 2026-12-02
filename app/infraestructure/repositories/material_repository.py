"""Repositorio de materiales con SQLAlchemy.

Todas las consultas usan parámetros enlazados (nunca texto concatenado), así que los
valores del cliente no pueden alterar el SQL (OWASP A03: inyección).
"""

from collections.abc import Sequence

from sqlalchemy import BigInteger, exists, func, literal, select, true
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.infraestructure.interfaces.material_repository import FiltrosMaterial, IMaterialRepository
from app.infraestructure.models import SECUENCIA_MATERIAL, Formula, FormulaComponente, Material


def _escapar_like(texto: str) -> str:
    """Escapa los comodines de LIKE para que el fragmento se busque literalmente."""
    return texto.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class MaterialRepository(IMaterialRepository):
    def __init__(self, sesion: AsyncSession) -> None:
        self._sesion = sesion

    async def listar_pagina(self, filtros: FiltrosMaterial, offset: int, limite: int) -> tuple[list[Material], int]:
        condiciones = []
        if filtros.nombre is not None:
            condiciones.append(Material.nombre.icontains(filtros.nombre, autoescape=True))
        for columna, valor in (
            (Material.categoria, filtros.categoria),
            (Material.unidad_medida, filtros.unidad_medida),
            (Material.estado, filtros.estado),
        ):
            if valor is not None:
                condiciones.append(columna == valor)

        # Una sola lectura mantiene el total y la página consistentes incluso con altas concurrentes.
        total = select(func.count().label("cantidad")).select_from(Material).where(*condiciones).subquery()
        orden = (func.length(Material.id_material), Material.id_material)
        desplazamiento = literal(min(offset, 2**63 - 1), type_=BigInteger)
        pagina = select(Material).where(*condiciones).order_by(*orden).offset(desplazamiento).limit(limite).subquery()
        ficha = aliased(Material, pagina)
        consulta = (
            select(total.c.cantidad, ficha)
            .select_from(total)
            .outerjoin(ficha, true())
            .order_by(func.length(ficha.id_material), ficha.id_material)
        )
        filas = (await self._sesion.execute(consulta)).all()
        return [material for _, material in filas if material is not None], filas[0][0]

    async def obtener_por_id(self, id_material: str, *, para_actualizar: bool = False) -> Material | None:
        return await self._sesion.get(Material, id_material, with_for_update=para_actualizar, populate_existing=para_actualizar)

    async def listar(self) -> Sequence[Material]:
        consulta = select(Material).order_by(Material.fecha_registro, Material.id_material)
        return (await self._sesion.scalars(consulta)).all()

    async def buscar_por_nombre(self, fragmento: str) -> Sequence[Material]:
        consulta = (
            select(Material)
            .where(Material.nombre.ilike(f"%{_escapar_like(fragmento)}%", escape="\\"))
            .order_by(Material.fecha_registro, Material.id_material)
        )
        return (await self._sesion.scalars(consulta)).all()

    async def existe_nombre(self, nombre: str, excluir_id: str | None = None) -> bool:
        condicion = func.lower(Material.nombre) == nombre.lower()
        if excluir_id is not None:
            condicion = condicion & (Material.id_material != excluir_id)
        return bool(await self._sesion.scalar(select(exists().where(condicion))))

    async def siguiente_numero(self) -> int:
        return int((await self._sesion.execute(select(SECUENCIA_MATERIAL.next_value()))).scalar_one())

    async def agregar(self, material: Material) -> None:
        self._sesion.add(material)
        await self._sesion.flush()  # INSERT dentro de la transacción: las restricciones se verifican ya

    async def pertenece_a_formulas(self, id_material: str, estados: Sequence[str]) -> bool:
        condicion = (
            (FormulaComponente.id_material == id_material)
            & (FormulaComponente.id_formula == Formula.id_formula)
            & Formula.estado.in_(list(estados))
        )
        return bool(await self._sesion.scalar(select(exists().where(condicion))))
