"""Configuración externalizada (patrón Externalized Configuration).

Toda la configuración se lee de variables de entorno (en desarrollo también de un
archivo ``.env``) con pydantic-settings. La misma imagen Docker corre en cualquier
entorno cambiando solo estas variables: URLs de las otras APIs, timeouts y
credenciales.
"""

from functools import lru_cache
from typing import Literal
from urllib.parse import quote

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Nombre de cabecera HTTP válido (token de RFC 9110).
_CABECERA_HTTP = r"^[A-Za-z0-9!#$%&'*+.^_`|~-]+$"


class Configuracion(BaseSettings):
    """Variables de entorno de la API (el nombre de la variable es el del campo en mayúsculas)."""

    # hide_input_in_errors: un valor inválido no aparece en el mensaje de error (ni en el log),
    # porque puede ser una clave.
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore", hide_input_in_errors=True)

    # --- Aplicación -------------------------------------------------------------
    app_nombre: str = "API Materiales y Fórmulas"
    app_version: str = "0.1.0"
    entorno: Literal["desarrollo", "pruebas", "produccion"] = "desarrollo"
    log_nivel: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    # Se envía en la cabecera X-Servicio-Origen de las llamadas salientes.
    nombre_servicio: str = "materiales-formulas"
    # Publica /docs (Swagger UI), /redoc y /openapi.json.
    docs_habilitada: bool = True

    # --- Base de datos (PostgreSQL) ------------------------------------------------
    # Si DATABASE_URL está definida, tiene prioridad sobre las variables POSTGRES_*.
    # Usuario y clave no tienen valor por defecto: deben venir del entorno (.env).
    database_url: str | None = None
    postgres_user: str | None = None
    postgres_password: SecretStr | None = None
    postgres_host: str = "postgres"
    # 5520 en lugar del puerto por defecto de PostgreSQL (ver docker-compose.yml).
    postgres_port: int = 5520
    postgres_db: str = "materiales_formulas"
    # Object Pool: conexiones reutilizadas entre peticiones.
    db_pool_size: int = Field(default=5, ge=1)
    db_max_overflow: int = Field(default=5, ge=0)
    # Timeout de 5 s para conectar, esperar una conexión del pool y ejecutar cada sentencia.
    db_timeout_s: float = Field(default=5.0, gt=0)

    # --- Integraciones HTTP (timeout de 5 s) ------------------------------------------
    http_timeout_s: float = Field(default=5.0, gt=0)
    # URL base de la API de cada célula, sin ruta ni barra final.
    inventario_url: str | None = None
    # Ruta definida en el backlog (HU-01 c4).
    inventario_ruta_materias_primas: str = "/inventario/materias-primas"
    # Ruta base definida en el backlog para HU-03 c4 (PATCH /inventario/articulos/{codigo}).
    # El cliente agrega ``/{codigo}`` al construir la URL.
    inventario_ruta_articulos: str = "/inventario/articulos"
    patent_sweep_url: str | None = None
    # HU-09: /api/v1/patentes/evaluar-formula. Vacía = la evaluación responde "no configurada".
    patent_sweep_ruta_evaluacion: str = Field(default="", pattern=r"^(?:/[^/].*)?$")
    # Patent Sweep autentica con JWT: el cliente hace login con este usuario y clave y envía el
    # token en "Authorization: Bearer". Vacíos = se llama sin token. Van los dos o ninguno.
    patent_sweep_ruta_login: str = Field(default="/api/v1/auth/login", pattern=r"^/[^/].*$")
    patent_sweep_usuario: str | None = None
    patent_sweep_clave: SecretStr | None = None
    # API keys que otras células nos asignaron (llamadas salientes, TT-01). Vacías = se llama
    # sin cabecera. Inventario la recibe en X-API-Key; Patent Sweep no usa API key (usa JWT).
    inventario_api_key: SecretStr | None = None
    inventario_api_key_cabecera: str = Field(default="X-API-Key", pattern=_CABECERA_HTTP)
    patent_sweep_api_key: SecretStr | None = None
    patent_sweep_api_key_cabecera: str = Field(default="X-API-Key", pattern=_CABECERA_HTTP)

    # --- Autenticación de las llamadas entrantes con API key (TT-01) -------------------------
    # "exigir": toda ruta protegida responde 401 sin una clave válida y la API no arranca si
    # falta alguna clave. "registrar": transición; una petición sin clave se atiende y queda
    # en el log (una clave inválida sigue respondiendo 401).
    api_key_modo: Literal["registrar", "exigir"] = "exigir"
    # Una clave por consumidor; se validan al crear la app (app/core/api_keys.py).
    api_key_materiales: SecretStr | None = None
    api_key_patent_sweep: SecretStr | None = None
    api_key_fabricacion: SecretStr | None = None
    # Circuit Breaker de cada cliente: fallos seguidos para abrir y segundos que permanece abierto.
    cb_umbral_fallos: int = Field(default=5, ge=1)
    cb_tiempo_abierto_s: float = Field(default=30.0, gt=0)

    @model_validator(mode="after")
    def _validar_credenciales_patent_sweep(self) -> "Configuracion":
        """Usuario y clave de Patent Sweep van juntos: con uno solo, HU-09 fallaría en cada llamada."""
        if self.patent_sweep_usuario is not None and not self.patent_sweep_usuario.strip():
            self.patent_sweep_usuario = None
        if self.patent_sweep_clave is not None and not self.patent_sweep_clave.get_secret_value().strip():
            self.patent_sweep_clave = None
        if (self.patent_sweep_usuario is None) != (self.patent_sweep_clave is None):
            raise ValueError("Defina PATENT_SWEEP_USUARIO y PATENT_SWEEP_CLAVE juntas, o ninguna de las dos")
        return self

    @property
    def url_base_datos(self) -> str:
        """URL de conexión de SQLAlchemy con el driver asíncrono asyncpg."""
        if self.database_url:
            return self.database_url
        if not self.postgres_user or not self.postgres_password:
            raise ValueError("Defina POSTGRES_USER y POSTGRES_PASSWORD (o DATABASE_URL) en el entorno")
        usuario = quote(self.postgres_user, safe="")
        clave = quote(self.postgres_password.get_secret_value(), safe="")
        return f"postgresql+asyncpg://{usuario}:{clave}@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"


@lru_cache
def obtener_configuracion() -> Configuracion:
    """Devuelve la configuración leída una sola vez por proceso."""
    return Configuracion()
