"""Las tools del agente fuera del RAG (Hito 8, Parte 2): contratos tipados, lectores y timeout.

Dos tools, una responsabilidad cada una (`docs/agent/tools-analysis.md` §4, C):

- `lookup_incidents`: consulta el gestor centralizado de incidencias (estado, categoría, origen,
  sucursal y fechas de una incidencia, o de las que cumplen unos filtros).
- `lookup_inventory`: consulta el stock de un producto del inventario.

Las dos leen de los servicios reales a través de un **lector** que solo expone lecturas
(`IncidentReader`, `InventoryReader`). Este paquete no importa `app`: la API construye los
adaptadores sobre el repositorio y el servicio reales (`app/modules/agent/readers.py`) y los
inyecta al compilar el grafo. Ningún lector tiene un método que escriba, y
`services/api/tests/test_agent_architecture.py` comprueba que este código no llama a ninguno.

Cada llamada a un lector se hace con un límite real de `TOOL_TIMEOUT_SECONDS` (`call_with_timeout`).
Los datos que salen de una tool son solo los de estos contratos: sin la `description` de una
incidencia (texto libre que puede llevar datos personales; no hace falta para el estado).
"""

import threading
from collections.abc import Callable
from typing import Literal, Protocol, TypedDict, TypeVar
from uuid import UUID

# Límite de cada llamada a una tool (segundos). En PostgreSQL, además, `statement_timeout`.
TOOL_TIMEOUT_SECONDS = 3
# Cuántos registros devuelve como mucho una tool, y cuántos si no se pide un número.
LOOKUP_LIMIT_MAX = 10
LOOKUP_LIMIT_DEFAULT = 5
# Un prefijo de UUID tiene al menos 8 caracteres hexadecimales (el primer grupo).
ID_PREFIX_MIN_LENGTH = 8

ToolName = Literal["incidents", "inventory"]
# Por qué una tool no dio un resultado utilizable. `no_reference`: la pregunta nombra un
# identificador que no es un UUID ni un prefijo válido (p. ej. «el ticket 482»).
ToolFailureCause = Literal["timeout", "unavailable", "not_found", "no_reference"]

_Result = TypeVar("_Result")


# --- Contratos de la tool de incidencias -------------------------------------------------------


class IncidentRecord(TypedDict):
    """Una incidencia tal como la devuelve la API (`IncidentRead`), sin `description`. Fechas ISO 8601."""

    id: str
    title: str
    category: str
    status: str
    origin: str
    branch: str
    created_at: str
    updated_at: str


class IncidentQuery(TypedDict):
    """Entrada de `lookup_incidents`. Un id completo, o un prefijo, o filtros (con el vocabulario de
    `nexova_shared.incidents`); `None` = sin ese criterio. `limit` entre 1 y `LOOKUP_LIMIT_MAX`."""

    incident_id: str | None
    id_prefix: str | None
    status: str | None
    category: str | None
    origin: str | None
    branch: str | None
    limit: int


class IncidentLookup(TypedDict):
    """Salida de `lookup_incidents`: `total` cuenta todas las que cumplen; `incidents`, hasta `limit`."""

    found: bool
    total: int
    incidents: list[IncidentRecord]


# --- Contratos de la tool de inventario --------------------------------------------------------


class StockRecord(TypedDict):
    """Los campos de stock de `AssetRead` (`GET /inventory/products`)."""

    id: int
    sku: str
    name: str
    category: str
    office: str
    current_stock: int


class InventoryQuery(TypedDict):
    """Entrada de `lookup_inventory`: el id de un producto, o un texto (nombre o SKU)."""

    product_id: int | None
    product: str | None
    limit: int


class InventoryLookup(TypedDict):
    found: bool
    total: int
    products: list[StockRecord]


# --- Lo que guarda el estado de una llamada ------------------------------------------------------


class ToolResult(TypedDict):
    """Una llamada a una tool: su entrada, su salida tipada (o `None`) y, si falló, la causa y la clase."""

    tool: ToolName
    input: IncidentQuery | InventoryQuery
    output: IncidentLookup | InventoryLookup | None
    cause: ToolFailureCause | None
    error_class: str | None


# --- Lectores: lo único que ven las tools de los servicios reales ------------------------------


class IncidentReader(Protocol):
    """Lecturas del gestor de incidencias (`IncidentRepository.get` y `.find`). Nada más."""

    def get(self, incident_id: UUID) -> IncidentRecord | None: ...

    def find(self, *, status: str | None = None, category: str | None = None, origin: str | None = None,
             branch: str | None = None) -> list[IncidentRecord]: ...


class InventoryReader(Protocol):
    """Lecturas del inventario (`inventory.service.get_asset` y `.list_assets`). Nada más."""

    def get(self, product_id: int) -> StockRecord | None: ...

    def all(self) -> list[StockRecord]: ...


# --- Errores y timeout -------------------------------------------------------------------------


class ToolTimeoutError(TimeoutError):
    """La tool no respondió en `TOOL_TIMEOUT_SECONDS`."""


class ToolNotConfiguredError(RuntimeError):
    """El grafo no tiene lector para esta tool (p. ej. `python -m agent.cli run` fuera de la API)."""


def call_with_timeout(function: Callable[[], _Result], timeout: float = TOOL_TIMEOUT_SECONDS) -> _Result:
    """Ejecuta `function` en un hilo y espera como mucho `timeout` segundos.

    Al agotarse lanza `ToolTimeoutError` y la corrida sigue (hacia el fallback). El hilo no se puede
    matar en Python: se abandona, y es daemon para que no retenga el cierre del proceso (los de un
    `ThreadPoolExecutor` no lo son: una lectura colgada bloquearía la parada de la API). Si `function`
    lanza dentro del plazo, se relanza su excepción tal cual.
    """
    outcome: dict[str, object] = {}
    finished = threading.Event()

    def target() -> None:
        try:
            outcome["value"] = function()
        except BaseException as error:  # noqa: BLE001 (se relanza en el hilo que espera)
            outcome["error"] = error
        finally:
            finished.set()

    threading.Thread(target=target, name="agent-tool", daemon=True).start()
    if not finished.wait(timeout):
        raise ToolTimeoutError(f"la tool no respondió en {timeout} s")
    if "error" in outcome:
        raise outcome["error"]  # type: ignore[misc]
    return outcome["value"]  # type: ignore[return-value]
