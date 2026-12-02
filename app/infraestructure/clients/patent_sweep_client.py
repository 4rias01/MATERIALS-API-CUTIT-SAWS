import httpx

from app.core.config import Configuracion
from app.core.exceptions import ErrorServicioExterno
from app.infraestructure.clients.base import ClienteHttpBase
from app.infraestructure.clients.circuit_breaker import CircuitBreaker
from app.infraestructure.interfaces.patent_sweep_client import IPatentSweepClient, SolicitudEvaluacion

SERVICIO = "patent-sweep"


class PatentSweepClient(ClienteHttpBase, IPatentSweepClient):
    def __init__(self, http: httpx.AsyncClient, config: Configuracion) -> None:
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

    async def solicitar_evaluacion(self, solicitud: SolicitudEvaluacion) -> None:
        if not self._ruta:
            raise ErrorServicioExterno(SERVICIO, ErrorServicioExterno.SIN_CONFIGURAR, detalle="Ruta de evaluación no configurada")
        cuerpo = {
            **solicitud,
            "componentes": [
                {**componente, "cantidad": float(componente["cantidad"])} for componente in solicitud["componentes"]
            ],
        }
        respuesta = await self._enviar("POST", self._ruta, json=cuerpo)
        if respuesta.status_code != 202:
            raise self._respuesta_inesperada(respuesta)
