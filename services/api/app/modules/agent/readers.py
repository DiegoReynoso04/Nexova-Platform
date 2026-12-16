"""Lectores del agente sobre los servicios reales: el gestor de incidencias y el inventario (Hito 8, Parte 2).

Implementan los Protocols de `agent.tools` (`IncidentReader`, `InventoryReader`) y son lo único
que el agente ve de cada servicio (transporte en proceso, `docs/agent/tools-analysis.md` §3):

- `IncidentRepositoryReader`: la **misma instancia** de `IncidentRepository` que usa el router del
  gestor (`app.state.incident_repository`), solo con `get` y `find`. Los filtros se validan con
  `nexova_shared.incidents.validate_filters` (el vocabulario no se repite aquí). Cada incidencia
  sale sin `description`.
- `InventoryServiceReader`: el motor del inventario (`app.state.inventory_engine`) con las funciones
  de lectura del servicio, `get_asset` y `list_assets` (el stock se calcula allí, no aquí), dentro
  de `read_only_session`: transacción de solo lectura, `statement_timeout` y siempre `rollback`.

Ninguno guarda el repositorio o el motor en un atributo público ni tiene otro método:
`tests/test_agent_readers.py` y `tests/test_agent_architecture.py` lo comprueban.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from uuid import UUID

from agent.tools import TOOL_TIMEOUT_SECONDS, IncidentRecord, StockRecord
from nexova_shared.incidents import validate_filters
from sqlalchemy import Engine, text
from sqlmodel import Session

from app.core.errors import AssetNotFoundError
from app.modules.incident_manager.models import Incident
from app.modules.incident_manager.repository import IncidentRepository
from app.modules.inventory import service as inventory_service
from app.modules.inventory.schemas import AssetRead

# El mismo límite que la espera del agente: si el agente deja de esperar, la consulta tampoco sigue viva.
STATEMENT_TIMEOUT_MS = int(TOOL_TIMEOUT_SECONDS * 1000)


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat()


def incident_record(incident: Incident) -> IncidentRecord:
    """Los campos de `IncidentRead` que necesita el agente: todos menos `description`."""
    return IncidentRecord(
        id=str(incident.id),
        title=incident.title,
        category=incident.category.value,
        status=incident.status.value,
        origin=incident.origin.value,
        branch=incident.branch.value,
        created_at=_iso(incident.created_at),
        updated_at=_iso(incident.updated_at),
    )


def stock_record(asset: AssetRead) -> StockRecord:
    return StockRecord(id=asset.id, sku=asset.sku, name=asset.name, category=asset.category.value,
                       office=asset.office.value, current_stock=asset.current_stock)


class IncidentRepositoryReader:
    """`agent.tools.IncidentReader` sobre el repositorio del gestor: solo `get` y `find`."""

    __slots__ = ("_repository",)

    def __init__(self, repository: IncidentRepository) -> None:
        self._repository = repository

    def get(self, incident_id: UUID) -> IncidentRecord | None:
        incident = self._repository.get(incident_id)
        return None if incident is None else incident_record(incident)

    def find(self, *, status: str | None = None, category: str | None = None, origin: str | None = None,
             branch: str | None = None) -> list[IncidentRecord]:
        # Un valor fuera del vocabulario lanza `IncidentValidationError` (el enrutador ya los descarta).
        filters = validate_filters({"status": status, "origin": origin, "branch": branch, "category": category})
        incidents = self._repository.find(status=filters.status, origin=filters.origin, branch=filters.branch,
                                          category=filters.category)
        return [incident_record(incident) for incident in incidents]


@contextmanager
def read_only_session(engine: Engine) -> Iterator[Session]:
    """Una sesión que no puede escribir y nunca confirma.

    - PostgreSQL: `SET TRANSACTION READ ONLY` (primera sentencia de la transacción: cualquier
      INSERT/UPDATE/DELETE falla con `ReadOnlySqlTransaction`) y `SET LOCAL statement_timeout`.
    - SQLite (solo tests): `PRAGMA query_only = ON` mientras dura la sesión.
    - Al salir, `rollback()` siempre; nunca `commit()`.
    """
    dialect = engine.dialect.name
    with Session(engine) as session:
        connection = session.connection()
        if dialect == "postgresql":
            connection.execute(text("SET TRANSACTION READ ONLY"))
            connection.execute(text(f"SET LOCAL statement_timeout = {STATEMENT_TIMEOUT_MS}"))
        elif dialect == "sqlite":
            connection.execute(text("PRAGMA query_only = ON"))
        try:
            yield session
        finally:
            session.rollback()
            if dialect == "sqlite":
                # La conexión de SQLite en memoria es compartida (StaticPool): se deja como estaba.
                session.connection().execute(text("PRAGMA query_only = OFF"))
                session.rollback()


class InventoryServiceReader:
    """`agent.tools.InventoryReader` sobre el servicio del inventario: solo `get` y `all`."""

    __slots__ = ("_engine",)

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def get(self, product_id: int) -> StockRecord | None:
        with read_only_session(self._engine) as session:
            try:
                asset = inventory_service.get_asset(session, product_id)
            except AssetNotFoundError:
                return None
        return stock_record(asset)

    def all(self) -> list[StockRecord]:
        with read_only_session(self._engine) as session:
            return [stock_record(asset) for asset in inventory_service.list_assets(session)]
