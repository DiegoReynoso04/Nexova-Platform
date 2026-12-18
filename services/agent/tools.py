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

import re
import threading
import unicodedata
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
# identificador que no es un UUID ni un prefijo válido (p. ej. «el ticket 482»). `unsupported_filter`:
# la pregunta solo da criterios que el gestor de incidencias no tiene (p. ej. «en Madrid»).
ToolFailureCause = Literal["timeout", "unavailable", "not_found", "no_reference", "unsupported_filter"]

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


class UnsupportedFilter(TypedDict):
    """Un criterio de la pregunta por el que el gestor de incidencias no puede filtrar.

    `filter`: el filtro cuyo vocabulario no tiene ese valor, u `other` si no corresponde a ninguno
    («urgentes»). `value`: el criterio tal como está escrito en la pregunta; `None` si lo que propuso el
    modelo no aparece en ella (nunca se cita texto del modelo)."""

    filter: Literal["status", "category", "origin", "branch", "other"]
    value: str | None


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
    """Una llamada a una tool: su entrada, su salida tipada (o `None`) y, si falló, la causa y la clase.

    `input` es `None` cuando el enrutador descartó la referencia de la pregunta (`no_reference`) o todos
    sus criterios (`unsupported_filter`): la tool no llega a llamar al lector."""

    tool: ToolName
    input: IncidentQuery | InventoryQuery | None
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


def bounded_limit(value: object) -> int:
    """`limit` entre 1 y `LOOKUP_LIMIT_MAX`; cualquier otra cosa, `LOOKUP_LIMIT_DEFAULT`."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        return LOOKUP_LIMIT_DEFAULT
    return min(value, LOOKUP_LIMIT_MAX)


# --- Las tools ---------------------------------------------------------------------------------


def lookup_incidents(reader: IncidentReader, query: IncidentQuery) -> IncidentLookup:
    """Consulta el gestor de incidencias: una por id, las de un prefijo de id, o las de unos filtros.

    - `incident_id`: `reader.get` (un UUID que no existe → `found=False`).
    - si no: `reader.find` con los filtros (AND, de la más reciente a la más antigua) y, si hay
      `id_prefix`, solo las que empiezan por él (con o sin guiones).
    `total` cuenta todas las que cumplen; se devuelven las `limit` primeras.
    """
    limit = bounded_limit(query["limit"])
    if query["incident_id"]:
        record = reader.get(UUID(query["incident_id"]))
        matches = [] if record is None else [record]
    else:
        matches = reader.find(status=query["status"], category=query["category"], origin=query["origin"],
                              branch=query["branch"])
        if query["id_prefix"]:
            prefix = query["id_prefix"].lower().replace("-", "")
            matches = [record for record in matches if record["id"].lower().replace("-", "").startswith(prefix)]
    return IncidentLookup(found=bool(matches), total=len(matches), incidents=list(matches[:limit]))


# Palabras que no identifican un producto («stock de hubs del almacén» → «hubs», «almacen»…).
_STOPWORDS = frozenset({"de", "del", "la", "el", "los", "las", "un", "una", "unos", "unas", "en", "y", "o", "para", "con"})


def _words(text: str) -> list[str]:
    """Minúsculas, sin tildes y partido en palabras (letras y dígitos)."""
    plain = "".join(char for char in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(char))
    return re.findall(r"[a-z0-9]+", plain)


def _stem(word: str) -> str:
    """Singular aproximado en español: «portátiles» → «portatil», «hubs» → «hub»."""
    if len(word) > 4 and word.endswith("es"):
        return word[:-2]
    if len(word) > 3 and word.endswith("s"):
        return word[:-1]
    return word


def product_matches(text: str, record: StockRecord) -> bool:
    """`text` es el SKU del producto, o cada palabra de `text` (de 2 o más caracteres) está en su nombre.

    Una palabra coincide si su singular aproximado es el de una palabra del nombre o el prefijo de
    una (`«hub usb» ~ «Hub USB-C»`). Sin sinónimos ni distancia de edición: si no coincide, la tool
    dice que no lo encuentra, nunca adivina otro producto."""
    if text.strip().casefold() == record["sku"].casefold():
        return True
    wanted = [_stem(word) for word in _words(text) if len(word) >= 2 and word not in _STOPWORDS]
    names = [_stem(word) for word in _words(record["name"])]
    return bool(wanted) and all(any(name == word or name.startswith(word) for name in names) for word in wanted)


def lookup_inventory(reader: InventoryReader, query: InventoryQuery) -> InventoryLookup:
    """Consulta el stock del inventario: un producto por id, o los que coinciden con un nombre o SKU."""
    limit = bounded_limit(query["limit"])
    if query["product_id"] is not None:
        record = reader.get(query["product_id"])
        matches = [] if record is None else [record]
    else:
        text = query["product"] or ""
        matches = [record for record in reader.all() if product_matches(text, record)]
    return InventoryLookup(found=bool(matches), total=len(matches), products=list(matches[:limit]))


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
