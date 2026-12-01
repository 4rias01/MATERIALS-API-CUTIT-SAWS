"""Demo aislada: python -m uvicorn tests.demo_hu03:app --host 127.0.0.1 --port 8521."""

from copy import deepcopy
from enum import StrEnum
from types import TracebackType
from typing import Any

from fastapi import FastAPI, Request

from app.api import dependencies
from app.core.config import Configuracion
from app.main import crear_app
from tests.dobles import AuditoriaRepositoryFalso, InventarioClientFalso, MaterialRepositoryFalso, UnitOfWorkFalsa
from tests.fabricas import un_material


class Escenario(StrEnum):
    NORMAL = "normal"
    DUPLICADO_INVENTARIO = "duplicado_inventario"
    INVENTARIO_CAIDO = "inventario_caido"
    FALLO_COMMIT = "fallo_commit"


def catalogo_inicial() -> MaterialRepositoryFalso:
    return MaterialRepositoryFalso([
        un_material(1, "Acero"),
        un_material(2, "Cobre"),
        un_material(3, "Plomo", estado="INACTIVO"),
    ])


def crear_demo() -> FastAPI:
    app = crear_app(Configuracion(
        _env_file=None,
        app_nombre="Materiales · Demo local HU-03",
        entorno="pruebas",
        docs_habilitada=True,
        database_url="postgresql+asyncpg://demo:demo@127.0.0.1:9/demo",
    ))
    catalogo = catalogo_inicial()
    inventario = InventarioClientFalso()
    escenario = Escenario.NORMAL
    reversiones = 0

    class UnidadDemo(UnitOfWorkFalsa):
        def __init__(self, copia: MaterialRepositoryFalso) -> None:
            super().__init__(fallar_en_commit=escenario == Escenario.FALLO_COMMIT)
            self.copia = copia

        async def commit(self) -> None:
            nonlocal catalogo
            await super().commit()
            catalogo = self.copia

        async def __aexit__(self, tipo: type[BaseException] | None, exc: BaseException | None, traza: TracebackType | None) -> None:
            nonlocal reversiones
            await super().__aexit__(tipo, exc, traza)
            reversiones += self.reversiones

    async def copia_catalogo(request: Request) -> MaterialRepositoryFalso:
        if not hasattr(request.state, "catalogo_hu03"):
            request.state.catalogo_hu03 = deepcopy(catalogo)
        return request.state.catalogo_hu03

    async def unidad(request: Request) -> UnidadDemo:
        return UnidadDemo(await copia_catalogo(request))

    @app.get("/demo/hu03", tags=["Demo HU-03"], summary="Ver escenario, llamadas y reversiones")
    async def estado() -> dict[str, Any]:
        return {
            "escenario": escenario,
            "actualizacionesInventario": [
                {"sku": sku, "nombre": nombre} for sku, nombre in inventario.actualizaciones
            ],
            "reversiones": reversiones,
        }

    @app.post("/demo/hu03/{modo}", tags=["Demo HU-03"], summary="Reiniciar datos y seleccionar escenario")
    async def preparar(modo: Escenario) -> dict[str, Any]:
        nonlocal catalogo, escenario, reversiones
        escenario = modo
        catalogo = catalogo_inicial()
        inventario.actualizaciones.clear()
        inventario.altas.clear()
        inventario.nombre_duplicado = modo == Escenario.DUPLICADO_INVENTARIO
        inventario.caido = modo == Escenario.INVENTARIO_CAIDO
        reversiones = 0
        return await estado()

    app.dependency_overrides.update({
        dependencies.obtener_repositorio_materiales: copia_catalogo,
        dependencies.obtener_unidad_de_trabajo: unidad,
        dependencies.obtener_repositorio_auditoria: AuditoriaRepositoryFalso,
        dependencies.obtener_cliente_inventario: lambda: inventario,
    })
    return app


app = crear_demo()
