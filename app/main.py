"""Punto de entrada de la API (``uvicorn app.main:app``).

Crea la aplicación FastAPI y, en el arranque (lifespan), los recursos compartidos que
viven mientras corre el proceso (patrones Object Pool e inyección con instancias
compartidas):

* El motor de SQLAlchemy con su pool de conexiones y la fábrica de sesiones.
* Un único ``httpx.AsyncClient`` (reutiliza conexiones) que comparten los clientes de
  las APIs de otras células, cada uno con su circuit breaker.
* El bus de eventos de dominio con sus suscriptores (log y métricas).

También registra el middleware de traceId, el manejador global de excepciones, los
routers, las métricas (/metrics) y la documentación OpenAPI (/docs).
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

from app.api.exception_handlers import registrar_manejadores
from app.api.middleware import TraceIdMiddleware
from app.api.routers import formulas, health, materiales
from app.core.api_keys import RegistroApiKeys
from app.core.config import Configuracion, obtener_configuracion
from app.core.events import BusEventos, registrar_evento_en_log
from app.core.logging import configurar_logging
from app.core.metrics import configurar_metricas, contar_evento
from app.core.openapi import DESCRIPCION, ETIQUETAS, ajustar_openapi
from app.infraestructure.clients import CircuitBreaker, InventarioClient
from app.infraestructure.clients.inventario_client import SERVICIO as SERVICIO_INVENTARIO
from app.infraestructure.clients.patent_sweep_client import SERVICIO as SERVICIO_PATENT_SWEEP
from app.infraestructure.clients.patent_sweep_client import PatentSweepClient
from app.infraestructure.database import crear_fabrica_sesiones, crear_motor

logger = logging.getLogger("app")


def crear_bus_eventos() -> BusEventos:
    bus = BusEventos()
    bus.suscribir(registrar_evento_en_log)
    bus.suscribir(contar_evento)
    return bus


@asynccontextmanager
async def ciclo_de_vida(app: FastAPI) -> AsyncIterator[None]:
    config: Configuracion = app.state.config
    motor = crear_motor(config)
    http = httpx.AsyncClient(
        timeout=httpx.Timeout(config.http_timeout_s),
        limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
    )
    app.state.motor = motor
    app.state.fabrica_sesiones = crear_fabrica_sesiones(motor)
    app.state.cliente_http = http
    # Clientes de otras células por nombre de servicio (aparecen en /health).
    app.state.clientes_externos = {
        SERVICIO_INVENTARIO: InventarioClient(
            http, config, CircuitBreaker(SERVICIO_INVENTARIO, config.cb_umbral_fallos, config.cb_tiempo_abierto_s)
        ),
        SERVICIO_PATENT_SWEEP: PatentSweepClient(http, config),
    }
    app.state.bus_eventos = crear_bus_eventos()
    logger.info(
        "API iniciada",
        extra={"version": config.app_version, "entorno": config.entorno, "inventarioUrl": config.inventario_url},
    )
    try:
        yield
    finally:
        await http.aclose()
        await motor.dispose()
        logger.info("API detenida")


def crear_app(config: Configuracion | None = None) -> FastAPI:
    config = config or obtener_configuracion()
    configurar_logging(config.log_nivel)
    # TT-01: falla cerrada. Si la configuración de API keys no es válida, la API no arranca.
    api_keys = RegistroApiKeys.desde_configuracion(config)

    app = FastAPI(
        title=config.app_nombre,
        version=config.app_version,
        description=DESCRIPCION,
        openapi_tags=ETIQUETAS,
        lifespan=ciclo_de_vida,
        docs_url="/docs" if config.docs_habilitada else None,
        redoc_url="/redoc" if config.docs_habilitada else None,
        openapi_url="/openapi.json" if config.docs_habilitada else None,
    )
    app.state.config = config
    app.state.api_keys = api_keys
    logger.info("Autenticación con API key", extra={"modo": api_keys.modo, "consumidores": [c.value for c in api_keys.consumidores]})

    app.add_middleware(TraceIdMiddleware)
    registrar_manejadores(app)

    app.include_router(health.router)
    app.include_router(materiales.router)
    app.include_router(formulas.router)

    configurar_metricas(app)
    ajustar_openapi(app)
    return app


app = crear_app()
