"""Configuración común de las pruebas.

* Pruebas unitarias (tests/unit): no necesitan base de datos ni APIs externas.
* Pruebas de integración (tests/integration): usan PostgreSQL. La URL se toma de
  ``TEST_DATABASE_URL``; si la base no responde, se omiten.
* Criterios de aceptación (tests/hu): una prueba por criterio de cada historia implementada
  (vacío hasta implementar la primera historia).
"""

import os
import secrets
from collections.abc import AsyncIterator

os.environ.setdefault("ENTORNO", "pruebas")
os.environ.setdefault("LOG_NIVEL", "WARNING")
# app.main crea una app al importarse con la configuración del entorno. Sin claves en el
# entorno, "registrar" evita que esa importación falle; las pruebas crean su propia app
# con configuracion_de_prueba (modo "exigir" y claves de prueba).
os.environ.setdefault("API_KEY_MODO", "registrar")

import httpx
import pytest
from fastapi import FastAPI

from app.core.config import Configuracion
from app.main import crear_app

# Base de datos inexistente: la conexión se rechaza de inmediato (puerto 9).
URL_SIN_BASE_DE_DATOS = "postgresql+asyncpg://nadie:nadie@127.0.0.1:9/ninguna"
# Sin valor por defecto (no se guardan credenciales en el repositorio): si no está definida,
# las pruebas de integración se omiten.
URL_BD_PRUEBAS = os.environ.get("TEST_DATABASE_URL", "")

# API keys de prueba (TT-01): se generan en cada ejecución, nunca se escriben en el código.
CLAVES_PRUEBA: dict[str, str] = {
    "api_key_materiales": secrets.token_hex(24),
    "api_key_patent_sweep": secrets.token_hex(24),
    "api_key_fabricacion": secrets.token_hex(24),
}
# Cabeceras de los operarios del módulo: el cliente de prueba puede usar todas las rutas.
CABECERAS_PRUEBA = {"X-API-Key": CLAVES_PRUEBA["api_key_materiales"]}


def configuracion_de_prueba(**valores: object) -> Configuracion:
    """Configuración aislada: no lee el archivo .env del desarrollador."""
    base: dict[str, object] = {
        "entorno": "pruebas",
        "log_nivel": "WARNING",
        "database_url": URL_SIN_BASE_DE_DATOS,
        "db_timeout_s": 2.0,
        "inventario_url": "http://inventario.prueba",
        "api_key_modo": "exigir",
        **CLAVES_PRUEBA,
    }
    base.update(valores)
    return Configuracion(_env_file=None, **base)  # type: ignore[call-arg]


@pytest.fixture
def config() -> Configuracion:
    return configuracion_de_prueba()


@pytest.fixture
async def app(config: Configuracion) -> AsyncIterator[FastAPI]:
    """Aplicación con su ciclo de vida (motor, clientes HTTP y bus de eventos) iniciado."""
    aplicacion = crear_app(config)
    async with aplicacion.router.lifespan_context(aplicacion):
        yield aplicacion


@pytest.fixture
async def cliente(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    """Cliente HTTP que llama a la API en memoria (sin servidor)."""
    transporte = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transporte, base_url="http://pruebas", headers=CABECERAS_PRUEBA) as c:
        yield c
