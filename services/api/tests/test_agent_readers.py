"""Lectores del agente sobre los servicios reales (Hito 8, Parte 2): `app/modules/agent/readers.py`.

- `IncidentRepositoryReader` lee el `IncidentRepository` real (TinyDB en un archivo temporal), sin
  `description`, y no escribe nada en el archivo (ni lo crea si no existe).
- `InventoryServiceReader` lee el servicio real del inventario sobre SQLite en memoria, dentro de
  `read_only_session`: una escritura dentro de la sesión falla y nunca hay `commit`.
- Cada lector expone solo sus dos métodos de lectura.
- Con `AGENT_READERS_TEST_DATABASE_URL` (un PostgreSQL **local**, nunca la demo) se comprueba además
  `SET TRANSACTION READ ONLY` y `statement_timeout` en PostgreSQL de verdad; sin ella, se omite.

Datos ficticios.
"""

import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from agent.tools import TOOL_TIMEOUT_SECONDS, IncidentReader, InventoryReader
from nexova_shared.incidents import IncidentValidationError, validate_incident_fields
from sqlalchemy import event, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlmodel import Session

from app.modules.agent.readers import (
    STATEMENT_TIMEOUT_MS,
    IncidentRepositoryReader,
    InventoryServiceReader,
    read_only_session,
)
from app.modules.incident_manager.repository import IncidentRepository
from app.modules.inventory.database import build_engine, init_db
from app.modules.inventory.models import Asset, AssetEntry, AssetExit

RECORD_KEYS = {"id", "title", "category", "status", "origin", "branch", "created_at", "updated_at"}
STOCK_KEYS = {"id", "sku", "name", "category", "office", "current_stock"}
USER_UUID = "00000000-0000-4000-8000-000000000000"
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


def draft(title: str, category: str = "technical_failure") -> object:
    return validate_incident_fields({"title": title, "description": "Descripción ficticia con un dato privado.",
                                     "category": category, "origin": "customer", "branch": "central"})


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class IncidentReaderTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "incidents.json"
        self.repository = IncidentRepository(self.path)
        self.first = self.repository.create(draft("Incidencia ficticia uno"))  # type: ignore[arg-type]
        self.second = self.repository.create(draft("Incidencia ficticia dos", "sla_breach"))  # type: ignore[arg-type]
        self.reader = IncidentRepositoryReader(self.repository)

    def test_it_implements_the_protocol_with_only_its_two_read_methods(self) -> None:
        reader: IncidentReader = self.reader
        self.assertEqual([name for name in dir(reader) if not name.startswith("_")], ["find", "get"])
        with self.assertRaises(AttributeError):
            reader.repository = self.repository  # type: ignore[attr-defined]

    def test_get_returns_the_api_fields_without_the_description(self) -> None:
        record = self.reader.get(self.first.id)
        assert record is not None
        self.assertEqual(set(record), RECORD_KEYS)
        self.assertEqual((record["id"], record["status"], record["category"], record["branch"]),
                         (str(self.first.id), "open", "technical_failure", "central"))
        self.assertEqual(record["created_at"], self.first.created_at.isoformat())
        self.assertNotIn("Descripción", str(record))

    def test_get_of_a_missing_id_is_none(self) -> None:
        self.assertIsNone(self.reader.get(uuid4()))

    def test_find_applies_the_filters_of_the_repository(self) -> None:
        self.assertEqual(len(self.reader.find()), 2)
        (only,) = self.reader.find(category="sla_breach")
        self.assertEqual(only["id"], str(self.second.id))
        self.assertEqual(self.reader.find(status="resolved"), [])

    def test_a_filter_outside_the_vocabulary_is_rejected_by_nexova_shared(self) -> None:
        with self.assertRaises(IncidentValidationError):
            self.reader.find(status="cerrada")

    def test_reading_does_not_change_the_file(self) -> None:
        before = file_hash(self.path)
        self.reader.get(self.first.id)
        self.reader.find(status="open")
        self.reader.get(uuid4())
        self.assertEqual(file_hash(self.path), before)

    def test_reading_without_a_database_does_not_create_it(self) -> None:
        missing = self.path.with_name("missing.json")
        reader = IncidentRepositoryReader(IncidentRepository(missing))
        self.assertEqual((reader.find(), reader.get(uuid4())), ([], None))
        self.assertFalse(missing.exists())


def sqlite_inventory() -> object:
    engine = build_engine("sqlite://")
    init_db(engine)
    with Session(engine) as session:
        hub = Asset(name="Hub USB-C de prueba", sku="TEST-PER-001", category="peripherals", office="Miami")
        paper = Asset(name="Resma de prueba", sku="TEST-OFF-001", category="office_supplies", office="Valencia")
        session.add_all([hub, paper])
        session.flush()
        session.add(AssetEntry(asset_id=hub.id, quantity=8, supplier="Proveedor ficticio", office="Miami", user_uuid=USER_UUID))
        session.add(AssetExit(asset_id=hub.id, quantity=1, exit_type="consumption", office="Miami", user_uuid=USER_UUID))
        session.commit()
    return engine


class InventoryReaderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = sqlite_inventory()
        self.addCleanup(self.engine.dispose)  # type: ignore[attr-defined]
        self.reader = InventoryServiceReader(self.engine)  # type: ignore[arg-type]
        self.commits: list[object] = []
        event.listen(self.engine, "commit", self.commits.append)

    def test_it_implements_the_protocol_with_only_its_two_read_methods(self) -> None:
        reader: InventoryReader = self.reader
        self.assertEqual([name for name in dir(reader) if not name.startswith("_")], ["all", "get"])

    def test_get_returns_the_stock_computed_by_the_service(self) -> None:
        records = {record["sku"]: record for record in self.reader.all()}
        self.assertEqual(set(records), {"TEST-PER-001", "TEST-OFF-001"})
        hub = self.reader.get(records["TEST-PER-001"]["id"])
        assert hub is not None
        self.assertEqual(set(hub), STOCK_KEYS)
        self.assertEqual((hub["current_stock"], hub["office"], hub["category"]), (7, "Miami", "peripherals"))
        self.assertEqual(records["TEST-OFF-001"]["current_stock"], 0)

    def test_get_of_a_missing_product_is_none(self) -> None:
        self.assertIsNone(self.reader.get(999))

    def test_reads_never_commit(self) -> None:
        self.reader.all()
        self.reader.get(1)
        self.reader.get(999)
        self.assertEqual(self.commits, [])

    def test_a_write_inside_the_read_only_session_fails_and_nothing_is_stored(self) -> None:
        with self.assertRaises(OperationalError), read_only_session(self.engine) as session:  # type: ignore[arg-type]
            session.connection().execute(text("DELETE FROM asset_exits"))
        with Session(self.engine) as session:  # type: ignore[arg-type]
            self.assertEqual(session.connection().execute(text("SELECT COUNT(*) FROM asset_exits")).scalar_one(), 1)

    def test_the_shared_connection_can_write_again_after_the_session(self) -> None:
        self.reader.all()
        with Session(self.engine) as session:  # type: ignore[arg-type]
            session.add(Asset(name="Otro", sku="TEST-OFF-002", category="office_supplies", office="Valencia"))
            session.commit()
        self.assertEqual(len(self.reader.all()), 3)

    def test_the_statement_timeout_is_the_tool_timeout(self) -> None:
        self.assertEqual(TOOL_TIMEOUT_SECONDS, 3)
        self.assertEqual(STATEMENT_TIMEOUT_MS, 3000)


@unittest.skipUnless(os.environ.get("AGENT_READERS_TEST_DATABASE_URL"),
                     "sin AGENT_READERS_TEST_DATABASE_URL (PostgreSQL local de pruebas)")
class PostgresReadOnlySessionTests(unittest.TestCase):
    """PostgreSQL de verdad: un contenedor efímero local, nunca Supabase."""

    def setUp(self) -> None:
        url = os.environ["AGENT_READERS_TEST_DATABASE_URL"]
        if make_url(url).host not in LOCAL_HOSTS:
            self.fail("AGENT_READERS_TEST_DATABASE_URL debe apuntar a un PostgreSQL local")
        self.engine = build_engine(url)
        self.addCleanup(self.engine.dispose)
        init_db(self.engine)
        with Session(self.engine) as session:
            session.connection().execute(text("TRUNCATE assets, asset_entries, asset_exits RESTART IDENTITY CASCADE"))
            session.add(Asset(name="Hub USB-C de prueba", sku="TEST-PER-001", category="peripherals", office="Miami"))
            session.commit()

    def test_the_transaction_is_read_only_with_the_tool_statement_timeout(self) -> None:
        with read_only_session(self.engine) as session:
            connection = session.connection()
            self.assertEqual(connection.execute(text("SHOW transaction_read_only")).scalar_one(), "on")
            self.assertEqual(connection.execute(text("SHOW statement_timeout")).scalar_one(), "3s")

    def test_a_write_fails_with_read_only_sql_transaction(self) -> None:
        with self.assertRaises(DBAPIError) as raised, read_only_session(self.engine) as session:
            session.connection().execute(text("DELETE FROM assets"))
        self.assertEqual(type(raised.exception.orig).__name__, "ReadOnlySqlTransaction")
        self.assertEqual(len(InventoryServiceReader(self.engine).all()), 1)

    def test_a_query_longer_than_the_timeout_is_cancelled(self) -> None:
        with self.assertRaises(DBAPIError) as raised, read_only_session(self.engine) as session:
            session.connection().execute(text("SELECT pg_sleep(5)"))
        self.assertEqual(type(raised.exception.orig).__name__, "QueryCanceled")

    def test_the_reader_reads_the_service_stock(self) -> None:
        (record,) = InventoryServiceReader(self.engine).all()
        self.assertEqual((record["sku"], record["current_stock"]), ("TEST-PER-001", 0))


if __name__ == "__main__":
    unittest.main()
