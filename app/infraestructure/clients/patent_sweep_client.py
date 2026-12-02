"""Cliente de la API de Patent Sweep (HU-09).

Contrato publicado por Patent Sweep en ``/v3/api-docs`` y verificado el 2026-12-02:

* Autenticación JWT: ``POST /api/v1/auth/login`` con ``{"username", "password"}`` responde 200
  ``{"accessToken", "tokenType": "Bearer", "expiresIn": <segundos>, ...}``. Las demás rutas
  exigen ``Authorization: Bearer <token>`` y responden 401 sin él.
* Evaluación (HU-09): ``POST /api/v1/patentes/evaluar-formula`` con ``formulaId`` (form-NNN) y
  ``ticketEvaluacionId`` (tck-NNN) responde 202. Los demás campos que enviamos los ignora.

El token se guarda en memoria (el cliente vive lo que vive la app) y se renueva
``MARGEN_RENOVACION_S`` antes de vencer. Si Patent Sweep responde 401 con un token vigente
(p. ej. porque reiniciaron y cambió la firma), se pide otro y se reintenta una sola vez.
Sin ``PATENT_SWEEP_USUARIO`` se llama sin token. El token y la clave nunca van al log.
"""

import asyncio
import time
from collections.abc import Callable
from typing import Any

import httpx
from pydantic import SecretStr

from app.core.config import Configuracion
from app.core.exceptions import ErrorServicioExterno
from app.infraestructure.clients.base import ClienteHttpBase
from app.infraestructure.clients.circuit_breaker import CircuitBreaker
from app.infraestructure.interfaces.patent_sweep_client import IPatentSweepClient, SolicitudEvaluacion

SERVICIO = "patent-sweep"

# Se renueva el token este tiempo antes de que venza, para no enviarlo a punto de expirar.
MARGEN_RENOVACION_S = 60.0
# Vigencia que se asume si el login no trae un ``expiresIn`` válido.
VIGENCIA_POR_DEFECTO_S = 300.0


class PatentSweepClient(ClienteHttpBase, IPatentSweepClient):
    def __init__(self, http: httpx.AsyncClient, config: Configuracion, reloj: Callable[[], float] = time.monotonic) -> None:
        super().__init__(
            SERVICIO,
            http,
            config.patent_sweep_url,
            config.http_timeout_s,
            CircuitBreaker(SERVICIO, config.cb_umbral_fallos, config.cb_tiempo_abierto_s),
            config.nombre_servicio,
            api_key=config.patent_sweep_api_key,
            cabecera_api_key=config.patent_sweep_api_key_cabecera,
        )
        self._ruta = config.patent_sweep_ruta_evaluacion
        self._ruta_login = config.patent_sweep_ruta_login
        self._credenciales = (
            (config.patent_sweep_usuario, config.patent_sweep_clave)
            if config.patent_sweep_usuario is not None and config.patent_sweep_clave is not None
            else None
        )
        self._reloj = reloj
        self._token: str | None = None
        self._vence_en = 0.0
        # Evita que varias peticiones simultáneas hagan login a la vez.
        self._bloqueo = asyncio.Lock()

    async def solicitar_evaluacion(self, solicitud: SolicitudEvaluacion) -> None:
        if not self._ruta:
            raise ErrorServicioExterno(SERVICIO, ErrorServicioExterno.SIN_CONFIGURAR, detalle="Ruta de evaluación no configurada")
        cuerpo = {
            **solicitud,
            "componentes": [
                {**componente, "cantidad": float(componente["cantidad"])} for componente in solicitud["componentes"]
            ],
        }
        respuesta = await self._enviar_autenticado("POST", self._ruta, cuerpo)
        if respuesta.status_code != 202:
            raise self._respuesta_inesperada(respuesta)

    # --- Autenticación JWT ------------------------------------------------------------------

    async def _enviar_autenticado(self, metodo: str, ruta: str, cuerpo: Any) -> httpx.Response:
        if self._credenciales is None:
            return await self._enviar(metodo, ruta, json=cuerpo)
        token = await self._obtener_token(self._credenciales)
        respuesta = await self._enviar(metodo, ruta, json=cuerpo, cabeceras=_bearer(token))
        if respuesta.status_code == 401:
            token = await self._obtener_token(self._credenciales, rechazado=token)
            respuesta = await self._enviar(metodo, ruta, json=cuerpo, cabeceras=_bearer(token))
        return respuesta

    async def _obtener_token(self, credenciales: tuple[str, SecretStr], rechazado: str | None = None) -> str:
        """Devuelve el token vigente o hace login. ``rechazado``: token que Patent Sweep no aceptó."""
        async with self._bloqueo:
            if self._token is not None and self._token != rechazado and self._reloj() < self._vence_en:
                return self._token
            self._token = None
            return await self._iniciar_sesion(*credenciales)

    async def _iniciar_sesion(self, usuario: str, clave: SecretStr) -> str:
        respuesta = await self._enviar(
            "POST", self._ruta_login, json={"username": usuario, "password": clave.get_secret_value()}
        )
        if respuesta.status_code != 200:
            # 400/401: usuario o clave mal configurados en el .env; se registra el código y el cuerpo.
            raise self._respuesta_inesperada(respuesta)
        datos = self._json(respuesta)
        token = datos.get("accessToken")
        if not isinstance(token, str) or not token.strip():
            raise self._respuesta_inesperada(respuesta, registrar_cuerpo=False)
        self._token = token.strip()
        self._vence_en = self._reloj() + _vigencia_util(datos.get("expiresIn"))
        return self._token


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _vigencia_util(expira_en: object) -> float:
    """Segundos que se usa el token: su vigencia menos el margen, sin bajar de la mitad."""
    if isinstance(expira_en, bool) or not isinstance(expira_en, int | float) or expira_en <= 0:
        expira_en = VIGENCIA_POR_DEFECTO_S
    return max(float(expira_en) - MARGEN_RENOVACION_S, float(expira_en) / 2)
