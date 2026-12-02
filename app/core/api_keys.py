"""API keys de los consumidores de esta API (TT-01).

Las células que nos llaman (Patent Sweep y Fabricación) y los operarios del módulo tienen
cada uno su propia clave, configurada por variable de entorno. Este módulo valida esa
configuración al crear la app y, en cada petición, identifica a qué
consumidor pertenece la clave recibida. La dependencia de FastAPI que la aplica a las rutas
está en ``app/api/seguridad.py``.

Ningún mensaje de error ni línea de log incluye el valor de una clave.
"""

import re
import secrets
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal, Self

from app.core.config import Configuracion


class Consumidor(StrEnum):
    """Quién llama a la API. El valor queda como origen en el log y en la auditoría."""

    MATERIALES = "materiales-formulas"  # operarios del módulo
    PATENT_SWEEP = "patent-sweep"
    FABRICACION = "fabricacion"


# Variable de entorno de cada consumidor (campo de Configuracion en minúsculas).
VARIABLES: dict[Consumidor, str] = {
    Consumidor.MATERIALES: "API_KEY_MATERIALES",
    Consumidor.PATENT_SWEEP: "API_KEY_PATENT_SWEEP",
    Consumidor.FABRICACION: "API_KEY_FABRICACION",
}

# 32 a 64 caracteres que se pueden enviar en una cabecera HTTP sin codificar.
_FORMATO = re.compile(r"[A-Za-z0-9._~+/=-]{32,64}")


class ConfiguracionApiKeysError(RuntimeError):
    """La configuración de API keys no permite iniciar la API (falla cerrada)."""


@dataclass(frozen=True, slots=True)
class RegistroApiKeys:
    modo: Literal["registrar", "exigir"]
    _claves: tuple[tuple[Consumidor, bytes], ...]

    @classmethod
    def desde_configuracion(cls, config: Configuracion) -> Self:
        """Valida las claves configuradas. Lanza ``ConfiguracionApiKeysError`` con la lista de
        problemas (nombres de variables, nunca valores)."""
        claves: list[tuple[Consumidor, bytes]] = []
        problemas: list[str] = []
        for consumidor, variable in VARIABLES.items():
            secreto = getattr(config, variable.lower())
            valor = secreto.get_secret_value().strip() if secreto is not None else ""
            if not valor:
                if config.api_key_modo == "exigir":
                    problemas.append(f"{variable} no está definida")
                continue
            if not _FORMATO.fullmatch(valor):
                problemas.append(f"{variable} debe tener entre 32 y 64 caracteres (letras, dígitos o - . _ ~ + / =)")
                continue
            claves.append((consumidor, valor.encode()))
        usadas: dict[bytes, Consumidor] = {}
        for consumidor, valor in claves:
            if valor in usadas:
                problemas.append(f"{VARIABLES[usadas[valor]]} y {VARIABLES[consumidor]} tienen la misma clave")
            usadas[valor] = consumidor
        if problemas:
            raise ConfiguracionApiKeysError(f"Configuración de API keys no válida (modo {config.api_key_modo}): " + "; ".join(problemas))
        return cls(config.api_key_modo, tuple(claves))

    @property
    def consumidores(self) -> tuple[Consumidor, ...]:
        return tuple(consumidor for consumidor, _ in self._claves)

    def identificar(self, clave: str) -> Consumidor | None:
        """Consumidor dueño de ``clave``, o None. Compara contra todas las claves en tiempo
        constante y sin detenerse en la primera coincidencia, para que el tiempo de respuesta
        no revele qué parte de la clave es correcta ni a quién pertenece."""
        recibida = clave.encode()
        encontrado: Consumidor | None = None
        for consumidor, valor in self._claves:
            if secrets.compare_digest(recibida, valor):
                encontrado = consumidor
        return encontrado

    def __repr__(self) -> str:  # nunca mostrar las claves
        return f"RegistroApiKeys(modo={self.modo!r}, consumidores={[c.value for c in self.consumidores]})"
