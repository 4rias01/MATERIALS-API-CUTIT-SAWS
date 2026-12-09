# API Materiales y Fórmulas · Cutit Saws Ltd.

API REST de la célula 1 de la plataforma backend de Cutit Saws (Desarrollo de Software II, 2026-2).
Implementa el **DAS v1.2** del módulo y el **product backlog V1.3**.

El catálogo permite registrar materiales en Inventario (HU-01), consultar su ficha técnica
y filtrar el listado en páginas de 10 materiales (HU-02). La HU-03 permite modificar las
propiedades de un material activo y sincroniza los cambios de nombre con Inventario.
La HU-04 inhabilita materiales con borrado lógico. La HU-05 registra fórmulas en estado BORRADOR y la HU-06
las consulta con búsqueda, filtros y ficha técnica. El CRUD básico conserva la búsqueda por nombre.

| Funciona hoy | Pendiente |
|---|---|
| Arquitectura en capas, inyección de dependencias, configuración por variables de entorno | |
| HU-05: `POST /formulas`, validación de componentes activos, registro en BORRADOR y ficha técnica | |
| HU-06: `GET /formulas` (búsqueda, filtros combinables y páginas de 10) y `GET /formulas/{id}` (ficha técnica y patentes en conflicto) | |
| HU-01 completa: DTO con los mensajes del criterio 2, servicio, repositorio y alta en Inventario (verificada en producción) | Pendientes con Patent Sweep: usuario de servicio y cómo nos llaman (sección 11) |
| HU-03, modificación de materiales activos. HU-04, inhabilitación con borrado lógico. CRUD básico de búsqueda por nombre | |
| Modelos ORM y migraciones Alembic de `auditoria` y `material` | |
| Unidad de trabajo (commit/rollback, timeout de 5 s), auditoría, eventos de dominio | |
| Cliente HTTP base (timeout de 5 s, circuit breaker, traceId) y cliente de Inventario | |
| traceId, logs JSON, manejador global de errores, `/health`, `/metrics`, Swagger | |
| Dockerfile, Docker Compose, Prometheus, Grafana, node-exporter, GitHub Actions, SonarCloud | |
| Pruebas unitarias, de integración y de aceptación de HU-01 (`tests/hu`) | |
| Análisis de seguridad en el CI: reglas de Bandit en ruff, Semgrep (OWASP Top 10) y pip-audit | |

---

## 1. Estructura

```
app/
├── main.py                     Arranque: crea la app, pool de BD, cliente HTTP compartido, middleware, routers
├── core/                       Utilidades transversales (las usan las tres capas)
│   ├── config.py               Configuración por variables de entorno (pydantic-settings)
│   ├── contexto.py             traceId y origen de la petición en curso
│   ├── logging.py              Logs en JSON con traceId
│   ├── exceptions.py           Errores para el cliente (con código HTTP) y fallos técnicos
│   ├── events.py               Bus de eventos de dominio (Observer)
│   ├── metrics.py              Métricas de Prometheus y /metrics
│   └── openapi.py              Documentación del contrato (/docs)
├── api/                        Capa de presentación (API REST)
│   ├── routers/                health.py · materiales.py
│   ├── schemas/                DTO de Pydantic (contratos de entrada y salida, camelCase)
│   ├── middleware.py           traceId por petición (Correlation ID)
│   ├── exception_handlers.py   Manejador global de excepciones
│   └── dependencies.py         Inyección de dependencias (raíz de composición)
├── business/                   Capa de lógica de negocio
│   ├── services/               base.py (transacción, auditoría, errores) · comandos.py · material_service.py · salud_service.py
│   └── domain/                 enums · errores · eventos · mensajes · value_objects
└── infraestructure/            Capa de acceso a datos
    ├── interfaces/             Contratos que usan los servicios (repositorios, clientes, unidad de trabajo)
    ├── repositories/           Implementaciones con SQLAlchemy
    ├── models/                 Modelos ORM (auditoria y material)
    ├── clients/                Cliente HTTP base + circuit breaker + cliente de Inventario
    ├── unit_of_work.py         Transacción: commit / rollback
    └── database.py             Motor, pool de conexiones y timeouts
migrations/                     Migraciones versionadas (Alembic)
tests/
├── conftest.py                 Fixtures comunes: app, cliente HTTP en memoria, configuración de prueba
├── unit/                       Sin base de datos: MaterialService (repositorio simulado con AsyncMock), rutas,
│                               objetos de valor, API, manejador de errores, clientes HTTP, servicio base, logging
├── integration/                Contra PostgreSQL (TEST_DATABASE_URL): API de materiales, repositorio y
│                               restricciones, unidad de trabajo, /health y migraciones
├── hu/                         Una o más pruebas por criterio de aceptación (hoy, HU-01)
├── fabricas.py                 Objetos del modelo con valores válidos para las pruebas
└── dobles/                     Unidad de trabajo, repositorios y clientes en memoria (Test Double)
monitoring/                     prometheus.yml y aprovisionamiento + tablero de Grafana
.github/workflows/ci.yml        Integración continua (develop): ruff, mypy, import-linter, pruebas, SonarCloud
.github/workflows/cd.yml        Despliegue continuo (main): imagen en GHCR y despliegue en EC2
pyproject.toml                  Configuración de ruff, mypy e import-linter
```

**Regla de dependencias** (la verifica `lint-imports`):
`api → business → infraestructure`, y todas pueden usar `core`. Ninguna capa importa de una
capa superior. Los servicios no importan FastAPI, Pydantic, SQLAlchemy ni httpx: reciben
interfaces. Solo `app/main.py` y `app/api/dependencies.py` conocen las clases concretas,
porque arman los objetos que se inyectan.

---

## 2. Puesta en marcha

Requisitos: Python 3.12 y Docker con el plugin Compose.

### Todo con Docker Compose

```bash
cp .env.example .env          # completar usuarios y claves; las URLs de otras células pueden quedar vacías
                              # API keys: generar las 3 de API_KEY_* o poner API_KEY_MODO=registrar (sección 6)
docker compose up --build     # usa docker-compose.yml + docker-compose.override.yml
```

| Servicio | URL |
|---|---|
| Swagger (contrato) | http://localhost:API_PUERTO_HOST/docs |
| Estado | http://localhost:API_PUERTO_HOST/health |
| Métricas | http://localhost:API_PUERTO_HOST/metrics |
| Grafana | http://localhost:3820 (usuario y clave del `.env`) |
| Prometheus | http://localhost:9520 |

**Puertos.** Ningún servicio usa el puerto por defecto de su producto, para no exponer puertos
predecibles: API 8520, PostgreSQL 5520, Prometheus 9520, Grafana 3820 y node-exporter 9530
(dentro de la red de Docker). En el host solo se publican `API_PUERTO_HOST` (del `.env`),
y Prometheus y Grafana únicamente en `127.0.0.1`. En desarrollo PostgreSQL se publica en
`127.0.0.1:POSTGRES_PUERTO_HOST` (5533 en `.env.example`).

### Materiales

| Método y ruta | Origen | Respuesta |
|---|---|---|
| `POST /materiales` | **HU-01** | 201 con el material y el mensaje de c7 · 400 (mensaje de c2) · 409 nombre repetido en el catálogo (c3) o en Inventario (c5) · 503 Inventario no disponible (c6) · 500 base de datos (c8) |
| `GET /materiales` | HU-02 | 200 con página, totales y materiales; filtros opcionales por nombre, categoría, unidad y estado |
| `GET /materiales/buscar?nombre=` | CRUD | 200 con los que contienen el texto (sin distinguir mayúsculas) |
| `GET /materiales/{id}` | HU-02 | 200 con la ficha técnica de nueve campos · 404 si el ID no existe |
| `PUT /materiales/{id}` | HU-03 | 200 con el material actualizado y el mensaje · 400 datos inválidos · 404 ID inexistente · 409 material inactivo o nombre duplicado · 503 fallo de Inventario · 500 fallo de base de datos |
| `DELETE /materiales/{id}` | HU-04 | 200 con `materialId`, `estado` (INACTIVO) y el mensaje · 400 ID sin formato `mat-NNN`, parámetros o cuerpo · 404 ID inexistente · 409 material ya INACTIVO o en fórmulas BORRADOR, EVALUANDO_PATENTE o APROBADA · 500 fallo de base de datos |

El POST recibe `nombre`, `categoria`, `unidadMedida`, `densidad` y `pureza`. Para editar,
consulta los valores actuales con `GET /materiales/{id}` y envía los cuatro campos obligatorios
`nombre`, `categoria`, `densidad` y `pureza` en el PUT. El ID, el SKU y la unidad de medida
son de solo lectura durante la edición. El material se identifica en la ruta, por ejemplo
`PUT /materiales/mat-001`. Enviar `ID` en el cuerpo devuelve 400 con el mensaje del criterio 2.8.
Un cambio de nombre, incluso solo de mayúsculas,
requiere confirmación de `PATCH /inventario/articulos/{codigo}`, donde `codigo` es el SKU.

`DELETE /materiales/{id}` (HU-04) no borra la fila: deja el material en INACTIVO, que sigue
apareciendo en `GET /materiales` y `GET /materiales/{id}` pero ya no se acepta en fórmulas nuevas
ni modificadas. No llama a Inventario, que conserva el artículo con su SKU y existencias. El
material se bloquea durante la inhabilitación, y el registro (HU-05) y la edición (HU-07) de
fórmulas bloquean sus materiales: si ambas operaciones coinciden, la segunda espera y ve el
resultado de la primera, así que nunca queda una fórmula vigente con un material INACTIVO.

Ejemplo de HU-01 (Inventario debe estar configurado en `INVENTARIO_URL`; si no, responde 503):

```bash
curl -s -X POST localhost:$API_PUERTO_HOST/materiales -H 'Content-Type: application/json' \
  -d '{"nombre": "Acero al carbono 1045", "categoria": "Materia Prima", "unidadMedida": "kg", "densidad": 7.85, "pureza": 98}'
# 201 {"materialId": "mat-001", "sku": "MP-00001", ..., "estado": "ACTIVO",
#      "mensaje": "Material 'Acero al carbono 1045' registrado exitosamente con el SKU MP-00001."}
```

### Fórmulas (HU-05)

`POST /formulas` recibe `nombre` (letras y espacios, máximo 80 caracteres),
`aplicacionTecnica` (alfanumérico, máximo 200) y `componentes`, con mínimo dos materiales
distintos. Cada componente recibe únicamente `materialId` y `cantidad` (> 0, máximo seis
dígitos enteros y tres decimales; entera si el material usa `und`). La unidad se toma del
catálogo. No consulta, reserva ni descuenta existencias, ni llama a Inventario.

```json
{
  "nombre": "Mezcla de corte",
  "aplicacionTecnica": "Corte de acero 1045",
  "componentes": [
    {"materialId": "mat-001", "cantidad": 2.125},
    {"materialId": "mat-002", "cantidad": 3}
  ]
}
```

Responde **201** con `formulaId` (`form-NNN` secuencial), nombre, aplicación técnica,
versión 1, estado BORRADOR, fechas UTC iguales, componentes (SKU, nombre, cantidad y unidad)
y el mensaje del backlog. Los errores responden **400** por contrato inválido,
**422** por materiales inexistentes/inactivos o cantidad fraccionaria para `und`,
**409** por nombre repetido sin distinguir mayúsculas y **500** por fallo de BD,
con rollback y traceId. Fórmula, componentes y auditoría se guardan en una sola transacción.

La migración `0004` agrega `formula`, `formula_componente` y `seq_formula`, sin modificar
los datos de materiales. El downgrade elimina únicamente las tablas y secuencia de HU-05.
La HU-08 publica `PATCH /formulas/{id}/descontinuar`. La HU-09 publica
`POST /formulas/{id}/evaluacion-patente`, asigna un ticket y deja la fórmula en
`EVALUANDO_PATENTE` cuando Patent Sweep responde `202`. Para habilitar la evaluación,
aplica la migración `0005` y configura Patent Sweep (sección 6).

```bash
pytest tests/hu/test_hu05_registrar_formula.py
pytest tests/integration/test_formula_api.py  # requiere TEST_DATABASE_URL
```

### Consultar fórmulas (HU-06)

`GET /formulas` acepta estos parámetros opcionales y combinables:

| Parámetro | Valor |
|---|---|
| `buscar` | Hasta 80 caracteres (letras, dígitos, espacios y guion). Coincidencia parcial en el código o el nombre, sin distinguir mayúsculas |
| `estado` | BORRADOR, EVALUANDO_PATENTE, APROBADA, RECHAZADA_POR_INFRACCION o DESCONTINUADA |
| `fechaRegistroDesde`, `fechaRegistroHasta` | DD/MM/AAAA, en UTC; ambos extremos se incluyen |
| `fechaUltimaActualizacionDesde`, `fechaUltimaActualizacionHasta` | DD/MM/AAAA, en UTC; ambos extremos se incluyen |
| `materiales` | `mat-NNN`, se repite el parámetro (`?materiales=mat-001&materiales=mat-002`, máximo 50). Devuelve las fórmulas que contienen **todos** |
| `pagina` | Entero ≥ 1 (por defecto 1) |

Responde **200** con `pagina`, `tamanoPagina` (10), `totalRegistros`, `totalPaginas` y `formulas`
(código, nombre, aplicación técnica, estado y fecha de última actualización). El listado va de
la fórmula actualizada más recientemente a la más antigua. Si nada coincide, el arreglo llega
vacío con el `mensaje` del criterio 6.1. Un parámetro no válido o desconocido responde **400**
con el mensaje de c5, sin consultar la base de datos.

`GET /formulas/{id}` devuelve la ficha técnica: código, nombre, aplicación técnica, versión,
estado, fechas y componentes (SKU, nombre, cantidad y unidad). Si la fórmula está en
`RECHAZADA_POR_INFRACCION`, agrega `patentesEnConflicto` con el dictamen de HU-10. Responde
**404** si el ID no existe o no tiene el formato `form-NNN`. Un fallo de la base de datos
responde **500** con el mensaje de c7 y el traceId. Las consultas no se auditan.

### Modificar una fórmula (HU-07)

`GET /formulas/{id}/edicion` carga los valores actuales para edición en estado
`BORRADOR` o `RECHAZADA_POR_INFRACCION`. Devuelve el código y los componentes
con el `materialId` que necesita el guardado. Si el estado bloquea la edición,
responde **409**. Para consultar la ficha técnica en cualquier estado, usa
`GET /formulas/{id}` (HU-06).

`PUT /formulas/{id}` usa el mismo cuerpo que el registro de fórmulas. Envía
`nombre`, `aplicacionTecnica` y la lista completa de `componentes` con
`materialId` y `cantidad`. El guardado incrementa la versión, deja la fórmula
en `BORRADOR` y devuelve **200** con la ficha técnica de HU-06 y un mensaje de éxito.

### Dictamen legal de patente (HU-10)

`POST /formulas/{id}/dictamen-patente` recibe el resultado de Patentes para una fórmula
en `EVALUANDO_PATENTE` y con el ticket activo coincidente:

```json
{
  "ticketEvaluacionId": "tck-001",
  "resultado": "INFRACCION",
  "patentesEnConflicto": [{"conflictoId": "001234", "titulo": "Método de corte 123"}]
}
```

`SIN_INFRACCION` exige el arreglo vacío y deja la fórmula `APROBADA`. `INFRACCION`
exige entre 1 y 50 patentes y la deja `RECHAZADA_POR_INFRACCION`. Cada patente requiere
un `conflictoId` de seis dígitos en una cadena y un título alfanumérico de 1 a 60 caracteres.
Responde 200 con `formulaId`, `ticketEvaluacionId`, `estado` y el mensaje del backlog;
400 por contrato inválido, 404 por fórmula inexistente o ID inválido, 409 por estado
o ticket incompatible y 500 por fallo de BD, con rollback y `traceId`.

**Dictamen del barrido automático (sin ticket).** Acordado con Patent Sweep el 2026-12-08
(opción B): su barrido revisa las fórmulas aprobadas y, si encuentra un conflicto con una
patente nueva, envía el dictamen **sin** `ticketEvaluacionId`:

```json
{
  "resultado": "INFRACCION",
  "patentesEnConflicto": [{"conflictoId": "100001", "titulo": "Aleación de hierro"}],
  "origen": "BARRIDO_AUTOMATICO",
  "mensaje": "Conflicto de patente detectado por barrido automático; requiere nueva revisión."
}
```

Sin ticket solo se acepta `INFRACCION` (un `SIN_INFRACCION` sin ticket da 400 con el mensaje
de ticket obligatorio) y solo sobre una fórmula `APROBADA`, que pasa a
`RECHAZADA_POR_INFRACCION` (200, `ticketEvaluacionId: null`). Si la fórmula ya está rechazada,
responde 200 y suma al dictamen las patentes que no tenía (el barrido puede enviar cada conflicto
por separado o reintentar). En otro estado responde 409. `origen` y `mensaje` son opcionales en
ambos tipos de dictamen y se guardan con él. Con ticket, todo sigue igual.

La migración `0006` agrega `formula.dictamen_legal` (JSONB). Aplicar `alembic upgrade head`
antes de iniciar la API. Estado, dictamen completo y auditoría se confirman en una misma
transacción; la fila se bloquea para impedir que dos dictámenes sobrescriban el resultado.

```bash
pytest tests/hu/test_hu10_dictamen_patente.py
pytest tests/integration/test_dictamen_patente_hu10.py  # requiere TEST_DATABASE_URL
```

### API en Python, base de datos en Docker (para desarrollar)

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env                       # completar y descomentar POSTGRES_HOST/POSTGRES_PORT
docker compose up -d postgres              # PostgreSQL en localhost:POSTGRES_PUERTO_HOST
alembic upgrade head
uvicorn app.main:app --reload --port 8520
```

---

## 3. Pruebas

```bash
pytest                                     # todo (las de integración se omiten si no hay PostgreSQL)
pytest tests/unit                          # rápidas, sin base de datos
pytest -m integracion                      # requiere TEST_DATABASE_URL
pytest --cov --cov-report=term-missing     # cobertura (el CI exige 80 %)
ruff check .                               # linter
mypy                                       # type checker
lint-imports                               # arquitectura: api -> business -> infraestructure -> core
```

**Análisis de seguridad (OWASP Top 10).** Lo corre el CI en cada PR y falla si hay hallazgos:
`ruff check .` incluye las reglas de Bandit (`S`), y el job *Análisis de seguridad* corre
Semgrep y pip-audit. Para correrlo en local, en un entorno virtual **aparte** (semgrep y FastAPI
piden versiones distintas de opentelemetry):

```bash
python3.12 -m venv .venv-seguridad && .venv-seguridad/bin/pip install -r requirements-seguridad.txt
.venv-seguridad/bin/semgrep scan --error --metrics=off --config p/owasp-top-ten --config p/python \
  --config p/secrets --config p/dockerfile --config p/docker-compose --config p/github-actions
.venv-seguridad/bin/pip-audit -r requirements.txt -r requirements-dev.txt   # dependencias con CVE conocidas (A06)
```

Las pruebas de integración usan `TEST_DATABASE_URL` (sin valor por defecto; si no está
definida se omiten), por ejemplo `postgresql+asyncpg://<usuario>:<clave>@127.0.0.1:<POSTGRES_PUERTO_HOST>/materiales_formulas_test`.
En el CI, PostgreSQL se levanta con `docker compose` y las credenciales salen de los secretos `POSTGRES_USER` y `POSTGRES_PASSWORD`.
Al empezar, aplican las migraciones desde cero en esa base: **no la apunten a una base con datos**.

```bash
docker compose exec postgres sh -c 'createdb -U "$POSTGRES_USER" materiales_formulas_test'
```

---

## 4. Cómo implementar una historia de usuario

HU-01 es el ejemplo de referencia: cada historia nueva recorre los mismos archivos.

| Paso | Dónde | HU-01 (ejemplo) |
|---|---|---|
| 1. Mensajes literales del backlog | `app/business/domain/mensajes.py` | `HU01_C2_1` … `HU01_C8` |
| 2. Reglas del dominio (objetos de valor, enums) | `app/business/domain/` | `NombreMaterial`, `Densidad`, `Pureza`, `Sku`, `EstadoMaterial` |
| 3. Tabla y migración (si hace falta) | `infraestructure/models/<tabla>.py` (importarla en `models/__init__.py`) + `alembic revision --autogenerate` | `models/material.py` + `0003_material_hu01.py` |
| 4. Contrato del repositorio y su implementación | `infraestructure/interfaces/` y `infraestructure/repositories/` | `existe_nombre`, `siguiente_numero`, `agregar` |
| 5. Cliente de otra célula (si hace falta) | Interfaz que hereda de `IClienteExterno` + clase que hereda de `ClienteHttpBase`; registrarlo en `app.state.clientes_externos` (`main.py`) | `IInventarioClient` + `InventarioClient` |
| 6. Comando de entrada del caso de uso | `app/business/services/comandos.py` | `RegistrarMaterialComando` |
| 7. Servicio | `app/business/services/<recurso>_service.py`, heredando de `ServicioBase` | `MaterialService.registrar` |
| 8. DTO de entrada y salida | `app/api/schemas/<recurso>.py`, heredando de `EsquemaEntrada` / `EsquemaSalida` | `MaterialCrearSolicitud`, `MaterialRegistradoRespuesta` |
| 9. Ruta | `app/api/routers/<recurso>.py` + `include_router` en `main.py` + etiqueta en `core/openapi.py` | `POST /materiales` |
| 10. Inyección de dependencias | `obtener_<recurso>_service` en `app/api/dependencies.py` | `obtener_material_service`, `obtener_cliente_inventario` |
| 11. Pruebas de aceptación | `tests/hu/test_huXX_*.py` (y los dobles que haga falta en `tests/dobles`) | `tests/hu/test_hu01_registrar_material.py` |

**Validación de entrada (400).** En el DTO, la tabla `mensajes_error` asocia cada
`(campo en camelCase, tipo de error de Pydantic)` con su mensaje (`"*"` = cualquier error del
campo) y los `@field_validator` usan los objetos de valor y lanzan `error_de_negocio(mensaje)`.
El manejador global responde 400 con ese texto y el traceId.

**Servicio.** Patrón general:

```python
class MaterialService(ServicioBase):
    @operacion_de_negocio("REGISTRAR_MATERIAL", "material", mensaje_error_bd=mensajes.HU01_C8, mensaje_servicio_externo=mensajes.HU01_C6)
    async def registrar(self, comando: RegistrarMaterialComando) -> Resultado[Material]:
        async with self._uow:  # Unit of Work: una transacción
            if await self._materiales.existe_nombre(comando.nombre):
                raise ConflictoError(formatear(mensajes.HU01_C3, Nombre=comando.nombre))
        ...
        async with self._uow:
            await self._materiales.agregar(material)
            self._auditar("REGISTRAR_MATERIAL", "material", material.id_material, 201)
            await self._uow.commit()
        self._publicar(TipoEvento.MATERIAL_REGISTRADO, materialId=material.id_material)
        return Resultado(material, formatear(mensajes.HU01_C7, Nombre=comando.nombre, SKU=sku))
```

No hace falta capturar los fallos de base de datos ni de las APIs externas: el decorador
`@operacion_de_negocio` los traduce al 500 o al 503 con el mensaje de la HU y registra los
rechazos en la auditoría. Mientras una ruta exista sin su lógica, el servicio puede lanzar
`NoImplementadoError("HU-XX")` (responde 501).

**Pruebas.** `tests/hu/test_huXX_*.py` con una prueba por criterio (código HTTP y mensaje).
Para probar sin base de datos, reemplazar el servicio o sus dependencias con
`app.dependency_overrides` y los dobles de `tests/dobles` (como el fixture `escenario` de
HU-01). Al agregar una tabla o secuencia, sumarla a `TABLAS` o `SECUENCIAS` en
`tests/integration/conftest.py`. `pytest` en
verde y Pull Request con la plantilla.

---

## 5. Base de datos

```bash
alembic upgrade head                          # aplicar migraciones (el contenedor lo hace al arrancar)
alembic revision --autogenerate -m "cambio"   # nueva migración después de cambiar un modelo
alembic check                                 # falla si modelos y migraciones difieren
```

- Tablas: `auditoria` (0001) y `material` (0003, HU-01). Las del MER se agregan con nuevas
  migraciones cuando se implementen sus historias.
- `material`: ID `mat-NNN` desde la secuencia `seq_material` de PostgreSQL (mínimo 3
  dígitos; una transacción revertida deja un salto en la numeración), SKU único, estado
  (`ACTIVO`/`INACTIVO`), nombre único sin distinguir mayúsculas (índice `lower(nombre)`) y
  restricciones CHECK de categoría, unidad de medida, densidad (> 0), pureza (0 a 100) y estado.
- Fechas `TIMESTAMP WITH TIME ZONE` (UTC), devueltas en ISO 8601.

> La migración `0003` reemplaza la tabla `material` del CRUD básico (`0002`, ID numérico, sin
> SKU ni estado). Sus filas no se pueden convertir porque el SKU solo lo asigna Inventario, así
> que no se borran: quedan en `material_crud_respaldo` (sin modelo ORM; `migrations/env.py`
> la excluye del autogenerate). El downgrade a `0002` la restaura. Cuando el equipo confirme
> que no se necesitan, se elimina con una migración nueva.

> La migración `0001` se reescribió para dejar solo la tabla `auditoria`. Si tienen una base
> local creada con una versión anterior, recréenla: `docker compose down -v` y
> `docker compose up` (borra los datos del volumen).

---

## 6. Integración con otras células

| | Inventario (célula 4) |
|---|---|
| Este módulo llama | `POST /inventario/materias-primas` (HU-01 c4) y `PATCH /inventario/articulos/{codigo}` (HU-03 c4) |
| Configuración | `INVENTARIO_URL`, `INVENTARIO_RUTA_MATERIAS_PRIMAS`, `INVENTARIO_RUTA_ARTICULOS`, `INVENTARIO_API_KEY` |
| URL base | `INVENTARIO_URL=http://<ip>:<puerto>`, sin ruta: `/actuator/health` no va en la variable |
| Contrato del alta | `{"nombre", "unidadMedida"}` → **201**; el SKU se lee de `articulo.codigo` |
| Contrato del cambio de nombre | `{"nombre"}` → **200** (no cambia existencias ni historial) |
| Errores | `{"codigo", "mensaje"}`. **409** nombre repetido (c5 de HU-01 y HU-03); 400, 401, 404, 429 o 5xx → 503 con el mensaje de c6 |
| Autenticación | Cabecera `X-API-Key`, exigida desde el 2026-12-02. Límite: 60 peticiones por minuto |
| Estado | Contrato confirmado (2026-12-01) y verificado en producción (2026-12-02): HU-01 c4, c5 y c7; HU-03 c4, c5 y c7 |

| | Patent Sweep |
|---|---|
| Este módulo llama | `POST /api/v1/patentes/evaluar-formula` (HU-09) con `formulaId` (form-NNN) y `ticketEvaluacionId` (tck-NNN) → **202**. Enviamos también `nombre`, `aplicacionTecnica` y `componentes`, que Patent Sweep ignora |
| Configuración | `PATENT_SWEEP_URL=https://patent-sweep.inmemorialake.dev`, `PATENT_SWEEP_RUTA_EVALUACION=/api/v1/patentes/evaluar-formula`, `PATENT_SWEEP_USUARIO`, `PATENT_SWEEP_CLAVE` (y `PATENT_SWEEP_RUTA_LOGIN`, por defecto `/api/v1/auth/login`) |
| Autenticación | **JWT, no API key.** El cliente hace login (`POST /api/v1/auth/login` con `username` y `password`), guarda el token en memoria y lo envía en `Authorization: Bearer`. Lo renueva 60 s antes de que venza (`expiresIn`, hoy 3600 s) y, si Patent Sweep responde 401, hace login de nuevo y reintenta una vez. Sin usuario configurado se llama sin token |
| Errores | 400, 401, 403 (sin rol SERVICIO o ADMINISTRADOR), 409 (ticket ya recibido) o 5xx → 503 con el mensaje de HU-09 c7; la fórmula queda en BORRADOR |
| Documentación | `https://patent-sweep.inmemorialake.dev/swagger-ui/index.html` · health: `/actuator/health` |
| Estado | Login y token verificados contra Patent Sweep el 2026-12-02. Falta la prueba de punta a punta de HU-09 y HU-10 desplegadas |

Usuario y clave van los dos o ninguno: con uno solo la API no arranca. Ni el token ni la clave
se registran en el log.

Todo cliente hereda de `ClienteHttpBase` (`app/infraestructure/clients/base.py`), así que sus
llamadas salientes tienen timeout total de 5 s, circuit breaker (5 fallos seguidos
lo abren por 30 s; configurable) y envían las cabeceras `X-Trace-Id` y `X-Servicio-Origen`.
Pedimos a las otras células que nos envíen `X-Trace-Id` para reutilizar el traceId.

### Autenticación con API key (TT-01)

Toda ruta de `/materiales` y `/formulas` exige la cabecera `X-API-Key`. No la exigen `/health`,
`/metrics` ni la documentación (`/docs`, que tiene el botón *Authorize* para probar con una
clave). La clave se valida antes que los parámetros y el cuerpo.

| Consumidor (origen en log y auditoría) | Variable | Puede usar |
|---|---|---|
| `materiales-formulas` (operarios del módulo) | `API_KEY_MATERIALES` | Todo |
| `patent-sweep` | `API_KEY_PATENT_SWEEP` | `GET /formulas/aprobadas`, `GET /formulas/{id}` y `POST /formulas/{id}/dictamen-patente` |
| `fabricacion` | `API_KEY_FABRICACION` | Todos los `GET` de `/materiales` y `/formulas` |

- Sin clave → **401**. Clave desconocida → **401**, y el intento queda en el log con el método,
  la ruta y la IP. Clave válida en una ruta no permitida → **403**.
- El origen de la auditoría y del log es el consumidor de la clave, no `X-Servicio-Origen`.
- Las claves se comparan en tiempo constante y nunca aparecen en respuestas, logs ni auditoría.
- `API_KEY_MODO=exigir` (por defecto): la API **no arranca** si falta alguna de las tres claves,
  si alguna no tiene de 32 a 64 caracteres o si dos son iguales. `API_KEY_MODO=registrar` es la
  transición: atiende las peticiones sin clave y las deja en el log
  (`docker compose logs api | grep "sin API key"`); una clave inválida sigue respondiendo 401.
- Generar una clave: `python3 -c "import secrets; print(secrets.token_hex(24))"`.

Llamadas salientes: `INVENTARIO_API_KEY` se envía en la cabecera `INVENTARIO_API_KEY_CABECERA`
(`X-API-Key`, confirmada con Inventario). Patent Sweep no usa API key sino JWT (tabla de
arriba); `PATENT_SWEEP_API_KEY` queda disponible por si algún día la piden y debe ir vacía. Si están vacías se llama sin clave. Si la otra célula responde 401 o 403, la operación
responde 503 con el mensaje de la HU y no persiste nada.

---

## 7. Errores, logs y auditoría

- Éxito: campos del recurso en camelCase y `mensaje` cuando el backlog lo define.
- Error: `{"mensaje": "...", "traceId": "..."}` y cabecera `X-Trace-Id`.

| Excepción (`app/core/exceptions.py`) | HTTP |
|---|---|
| Error de validación del DTO / `SolicitudInvalidaError` | 400 |
| `NoAutenticadoError` (sin API key o no válida) | 401 |
| `PermisoDenegadoError` (el consumidor no puede usar la ruta) | 403 |
| `RecursoNoEncontradoError` | 404 |
| `ConflictoError` | 409 |
| `ReglaDeNegocioError` | 422 |
| `ErrorInterno` (BD caída o timeout) / cualquier error no controlado | 500 |
| `NoImplementadoError` (HU pendiente) | 501 |
| `DependenciaNoDisponibleError` (API de otra célula) | 503 |

- Logs: una línea JSON por evento en la salida estándar (`docker compose logs api`), con
  `traceId` y `origen`. Buscar un error por su traceId: `docker compose logs api | grep <traceId>`.
- Auditoría (tabla `auditoria`, solo inserción): cada escritura exitosa (en la misma
  transacción) y cada rechazo o fallo de una escritura (en una transacción propia), con fecha,
  operación, recurso, código HTTP, origen y traceId. Las consultas no se auditan.

---

## 8. Monitoreo

- `GET /health`: 200 si la API alcanza su base de datos, 503 si no; incluye el estado del
  circuit breaker de cada cliente registrado en `app.state.clientes_externos` (`inventario` y
  `patent-sweep`): CERRADO (normal), ABIERTO (5 fallos seguidos: se rechazan las llamadas por 30 s)
  o SEMIABIERTO (se prueba una llamada). Lo usan el `HEALTHCHECK` de Docker y el pipeline después de desplegar.
- `GET /metrics`: peticiones por ruta y código, latencia, memoria del proceso, llamadas a otras
  células, circuit breakers y eventos de negocio.
- Prometheus recoge la API y node-exporter (CPU, memoria y disco de la EC2) cada 15 s.
- Grafana carga sola la fuente de datos y el tablero **API Materiales y Fórmulas**
  (`monitoring/grafana/dashboards/materiales-api.json`).

---

## 9. CI/CD y despliegue

**Integración continua** (`.github/workflows/ci.yml`), en cada Pull Request y push a `develop`:

1. Calidad: linter (`ruff`, con las reglas de seguridad de Bandit), type checker (`mypy`) y
   validación de arquitectura (`import-linter`).
2. Seguridad: Semgrep (OWASP Top 10, secretos, Dockerfile, compose y GitHub Actions) y
   pip-audit (dependencias con vulnerabilidades conocidas).
3. Pruebas unitarias y de integración contra PostgreSQL (levantado con `docker compose`),
   cobertura mínima del 80 % y análisis de SonarCloud con quality gate.
4. Build de la imagen Docker (sin publicarla).

**Despliegue continuo** (`.github/workflows/cd.yml`), en cada push a `main` (al fusionar `develop`):
se publica la imagen en GHCR (`ghcr.io/<propietario>/materiales-formulas-api:<commit>` y `:latest`)
y se despliega en la EC2 por SSH; al final se verifica `/health`.

**Configuración única en GitHub**

1. *Settings → Branches*: regla para `develop` con "Require a pull request before merging",
   1 aprobación y los checks obligatorios **Linter, type checker y arquitectura**,
   **Análisis de seguridad (OWASP)**, **Pruebas, cobertura y SonarCloud** y
   **Build de la imagen Docker**; regla para `main` con
   "Require a pull request before merging" (solo se fusiona `develop`).
2. *Settings → Secrets and variables → Actions*: `SONAR_TOKEN`, `EC2_HOST`, `EC2_USUARIO`,
   `EC2_LLAVE_SSH`, `POSTGRES_USER` y `POSTGRES_PASSWORD` (BD de pruebas del CI), y opcionalmente
   la variable `EC2_DIRECTORIO`.

**SonarCloud**: importar el repositorio, desactivar *Automatic Analysis* (el análisis lo hace
el pipeline), generar el token y poner la organización y la llave del proyecto en
`sonar-project.properties`.

**EC2 (una sola vez)**

```bash
# Docker Engine y el plugin Compose instalados; el usuario SSH en el grupo docker.
mkdir -p ~/materiales-formulas && cd ~/materiales-formulas
nano .env      # copiar .env.example y completar: usuarios, claves y URLs de las otras células
```

Grupo de seguridad: 22 (SSH del pipeline) y `API_PUERTO_HOST` (API), abierto a todas las ipv4 
usando la clave pem como seguridad.
PostgreSQL y node-exporter no se publican; Prometheus y Grafana solo escuchan en localhost de
la EC2 (`ssh -L 9520:localhost:9520 -L 3820:localhost:3820 ...` para verlos).

**Volver a una versión anterior** (en la EC2):
`API_IMAGEN=ghcr.io/<propietario>/materiales-formulas-api API_TAG=<commit anterior> docker compose up -d api`.

---

## 10. Patrones del DAS en el código

| Patrón / táctica | Dónde |
|---|---|
| Layered Architecture | `app/api`, `app/business`, `app/infraestructure`, `app/core` + `lint-imports` |
| DTO · Canonical Schema | `app/api/schemas/` (camelCase, `extra="forbid"`) |
| Tabla de auditoría | `app/infraestructure/models/auditoria.py`, `repositories/auditoria_repository.py`, `ServicioBase._auditar` |
| Observer | `app/core/events.py` (suscriptores: log y métricas) |
| Correlation ID | `app/api/middleware.py`, `app/core/contexto.py`, `app/infraestructure/clients/base.py` |
| Unit of Work | `app/infraestructure/unit_of_work.py` |
| Transaction Script | Cada método de servicio + `@operacion_de_negocio` (`app/business/services/base.py`) |
| Global Exception Handler | `app/api/exception_handlers.py` |
| Timeout | `app/infraestructure/database.py` (BD) y `app/infraestructure/clients/base.py` (HTTP) |
| Circuit Breaker | `app/infraestructure/clients/circuit_breaker.py` |
| Dependency Injection | `app/api/dependencies.py` (`Depends`) |
| Object Pool | Pool de conexiones (`database.py`) y un `httpx.AsyncClient` compartido (`main.py`) |
| Gateway | `app/infraestructure/clients/` |
| Repository | `app/infraestructure/interfaces/` + `app/infraestructure/repositories/` |
| Service Layer | `app/business/services/` |
| Externalized Configuration | `app/core/config.py`, `.env.example`, `docker-compose.yml`, secretos de GitHub |
| Application Metrics · Health Endpoint | `app/core/metrics.py`, `/metrics`, `app/api/routers/health.py` |
| Contenerización · límites de recursos | `Dockerfile`, `docker-compose.yml` |
| Test Double | `tests/dobles/` |

Soft Delete: `MaterialService.inhabilitar` (HU-04) cambia el estado a INACTIVO y conserva la fila.
Pagination: listados de materiales (HU-02), fórmulas (HU-06) y fórmulas aprobadas (HU-11).
Los patrones que dependen de historias aún no implementadas (Specification y State en las
fórmulas) se agregan junto con esas historias.

Autenticación: API key por consumidor con permisos por ruta (`app/core/api_keys.py`,
`app/api/seguridad.py`, sección 6). No hay usuarios ni roles: el enunciado excluye la
autenticación avanzada. El DAS debe actualizarse, porque hoy excluye la autenticación del alcance.

---

## 11. Decisiones y pendientes

### POR ACORDAR con otras células

Inventario quedó resuelto el 2026-12-02 (sección 6): alta, cambio de nombre, errores y API key.

Patent Sweep: URL, ruta de evaluación y autenticación JWT resueltas el 2026-12-02 (sección 6). Falta:

1. **Usuario de servicio** con rol `SERVICIO` para nuestras llamadas (hoy se usa `admin`).
2. **Cómo nos llaman**: que envíen `X-API-Key` y que el cuerpo del dictamen (HU-10) coincida con
   el nuestro. Usan `GET /formulas/aprobadas`, `GET /formulas/{id}` y el dictamen (confirmado el
   2026-12-02).
3. Uso de la cabecera `X-Trace-Id` por ambas células.

### Vacíos del backlog en HU-01 (confirmar con el PO)

1. Un campo enviado con `null`, o un Nombre vacío o solo con espacios, se trata como omitido
   (mensaje "es obligatorio").
2. Un Nombre que no es texto (p. ej. un número JSON) responde "contiene caracteres no permitidos".
3. "Máximo N caracteres" en Densidad y Pureza cuenta dígitos y punto decimal del número sin
   ceros a la derecha del decimal (7.850 → "7.85" → 4 caracteres).
4. Si Inventario devuelve un Código de artículo que no tiene el formato MP-00000, se trata como
   una falla de Inventario (503 con el mensaje de c6) y no se guarda el material.
5. Si dos peticiones registran el mismo nombre a la vez, el índice único rechaza la segunda y
   se responde 409 con el mensaje de c3 (Inventario ya habrá registrado el artículo; queda en
   el log con su SKU).
6. El ID usa mínimo 3 dígitos (mat-001 … mat-999, mat-1000).

### Interpretación de HU-04 y HU-06 (confirmar con el PO)

1. HU-04 c3: un ID sin el formato `mat-NNN`, los parámetros de consulta o un cuerpo en el
   `DELETE` son una "estructura no válida" y responden 400. A diferencia de HU-02 y HU-03, el c4
   de HU-04 no dice "incluso si no tiene el formato".
2. HU-06: las fechas de los filtros se interpretan en UTC, igual que las que devuelve la API, y
   los rangos incluyen el día inicial y el final completos.
3. HU-06 c5.2 y c5.3: `[NombreFiltro]` usa el nombre del filtro del criterio 1 (p. ej.
   "Fecha de registro desde"); c5.1 usa el nombre del parámetro (p. ej. `pagina`).
4. HU-06: `buscar` admite letras, dígitos, espacios y el guion (para buscar por código);
   `materiales` admite máximo 50 IDs, y un ID que no existe no es un error: no hay fórmulas que lo
   contengan, así que se responde el listado vacío. Una página mayor que `totalPaginas` devuelve
   el arreglo vacío con los totales reales, sin el mensaje de c6.1.

### Decisiones tomadas en este código

- Validaciones de contrato → **400** (no el 422 por defecto de FastAPI); 422 se reserva para
  reglas de negocio. HU pendiente → 501.
- Mensajes genéricos fuera del backlog: solicitud no válida sin mensaje propio (400), ruta
  inexistente (404), método no permitido (405) y error no controlado (500), en `mensajes.py`.
- Fechas `TIMESTAMPTZ` en lugar de `TIMESTAMP` (la figura del MER), para devolver UTC en ISO 8601.
- Imagen `postgres:16` (Debian) en lugar de Alpine, para que `lower()` trate bien las tildes.
- Los rechazos por validación del DTO (400) quedan en el log, no en la tabla de auditoría
  (no llegan a la capa de negocio).
- `/health` responde 503 solo si falla la base de datos propia; si otra célula falla, la API
  sigue sana y las operaciones que la usan responden 503.
- Un solo proceso de Uvicorn (las métricas viven en memoria del proceso).
- Diferencias con la tabla de atributos del DAS: el código usa `app/api/routers`,
  `app/business/services` y `app/api/exception_handlers.py` (secciones 1.5 y 2); en la tabla
  aún aparecen `v1/endpoints`, `use_cases` y el manejador en `app/core`.
