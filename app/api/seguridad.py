"""Autenticación de las llamadas entrantes con API key (TT-01).

``autenticar`` se agrega como dependencia de los routers protegidos
(``APIRouter(dependencies=[Depends(autenticar)])``). FastAPI la resuelve antes de validar
los parámetros y el cuerpo, así que una petición sin clave recibe 401 y no un 400 que
revele el contrato. ``/health``, ``/metrics`` y la documentación no la usan.

Los permisos se comparan con la plantilla de la ruta (p. ej. ``/formulas/{id}/dictamen-patente``)
y el método, no con la URL recibida.
"""

import logging
from collections.abc import Callable
from typing import Annotated

from fastapi import Request, Security
from fastapi.security import APIKeyHeader

from app.business.domain import mensajes
from app.core.api_keys import Consumidor, RegistroApiKeys
from app.core.contexto import establecer_origen
from app.core.exceptions import NoAutenticadoError, PermisoDenegadoError

logger = logging.getLogger("app.seguridad")

CABECERA_API_KEY = "X-API-Key"

_esquema = APIKeyHeader(
    name=CABECERA_API_KEY,
    scheme_name="ApiKey",
    description="API key asignada a cada célula consumidora.",
    auto_error=False,  # los 401 llevan los mensajes y el traceId del proyecto
)

# Patent Sweep consulta las aprobadas (HU-11) y la ficha de una fórmula (HU-06), y envía el dictamen (HU-10).
_RUTAS_PATENT_SWEEP = frozenset(
    {
        ("GET", "/formulas/aprobadas"),
        ("GET", "/formulas/{id}"),
        ("POST", "/formulas/{id}/dictamen-patente"),
    }
)


def _solo_consultas(metodo: str, ruta: str) -> bool:
    return metodo == "GET" and ruta.startswith(("/materiales", "/formulas"))


# Servicios que puede usar cada consumidor (TAREAS_TECNICAS.md, TT-01 punto 3).
PERMISOS: dict[Consumidor, Callable[[str, str], bool]] = {
    Consumidor.MATERIALES: lambda metodo, ruta: True,
    Consumidor.PATENT_SWEEP: lambda metodo, ruta: (metodo, ruta) in _RUTAS_PATENT_SWEEP,
    Consumidor.FABRICACION: _solo_consultas,
}


def tiene_permiso(consumidor: Consumidor, metodo: str, ruta: str) -> bool:
    return PERMISOS[consumidor](metodo.upper(), ruta)


async def autenticar(request: Request, clave: Annotated[str | None, Security(_esquema)]) -> None:
    registro: RegistroApiKeys = request.app.state.api_keys
    plantilla = getattr(request.scope.get("route"), "path", request.url.path)
    cliente = request.client
    datos = {"metodo": request.method, "ruta": request.url.path, "ip": cliente.host if cliente else None}

    if not clave or not clave.strip():
        if registro.modo == "registrar":
            logger.warning("Petición sin API key atendida (modo registrar)", extra=datos)
            return
        logger.info("Petición rechazada: sin API key", extra=datos)
        raise NoAutenticadoError(mensajes.TT01_SIN_API_KEY)

    consumidor = registro.identificar(clave.strip())
    if consumidor is None:
        logger.warning("Petición rechazada: API key no válida", extra=datos)
        raise NoAutenticadoError(mensajes.TT01_API_KEY_INVALIDA)

    if not tiene_permiso(consumidor, request.method, plantilla):
        logger.info("Petición rechazada: el consumidor no tiene permiso", extra={**datos, "consumidor": consumidor.value})
        raise PermisoDenegadoError(
            mensajes.formatear(mensajes.TT01_SIN_PERMISO, NombreConsumidor=consumidor.value, Metodo=request.method, Ruta=request.url.path)
        )

    establecer_origen(consumidor.value)
    request.state.origen = consumidor.value
