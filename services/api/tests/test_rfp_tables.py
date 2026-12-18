"""Tablas `rfp_*` y su migración (Hito 9, Parte 1).

Ningún test conecta con Supabase: el DDL se compila con el dialecto de PostgreSQL y las
restricciones se prueban en SQLite. La migración real se prueba aparte, en un PostgreSQL
local efímero (docs/rfp/review.es.md).
"""

import contextlib
import io
import subprocess
import sys
import unittest
from unittest import mock
from uuid import uuid4

from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.schema import CreateTable
from sqlmodel import Session

from app.core.config import Settings
from app.modules.inventory.database import build_engine, init_db
from app.modules.inventory.models import utc_now
from app.modules.rfp import migrate
from app.modules.rfp.models import RFP_TABLES, RfpDepartmentSection, RfpMetadata, RfpPipelineRun, RfpTicket

from .support import SERVICE_ROOT, TEST_DATABASE_URL, capture_logs

HOST = "db.example.invalid"
DEMO_URL = f"postgresql://probeuser:probe-secret-value@{HOST}:6543/postgres"
LOCAL_URL = "postgresql://probeuser:probe-secret-value@127.0.0.1:5432/rfp_test"
NAMES = ["rfp_tickets", "rfp_metadata", "rfp_department_sections", "rfp_pipeline_runs"]
IN_PLACE = {
    table.name: migrate.TableState(True, frozenset(str(index.name) for index in table.indexes), True, False) for table in RFP_TABLES
}


def ddl(name: str) -> str:
    table = next(table for table in RFP_TABLES if table.name == name)
    return " ".join(str(CreateTable(table).compile(dialect=postgresql.dialect())).split())


def ticket(**changes: object) -> RfpTicket:
    return RfpTicket(**({"original_filename": "rfp.pdf", "raw_pdf_path": "data/raw/rfp/x.pdf"} | changes))


def metadata(ticket_id: object, **changes: object) -> RfpMetadata:
    values: dict[str, object] = {
        "ticket_id": ticket_id, "is_rfp": True, "classification_confidence": 0.9, "classification_reason": "Pide una propuesta.",
        "markdown_chars": 10, "markdown_words": 2, "markdown_tokens_estimated": 3,
    }
    return RfpMetadata(**(values | changes))


class SchemaTests(unittest.TestCase):
    def test_the_four_tables_in_creation_order(self) -> None:
        self.assertEqual([table.name for table in RFP_TABLES], NAMES)

    def test_business_and_technical_state_are_separate_columns(self) -> None:
        sql = ddl("rfp_tickets")
        for fragment in (
            "ticket_id UUID NOT NULL",
            "CHECK (status IN ('analizando', 'descartado', 'analisis_completo'))",
            "CHECK (pipeline_state IN ('queued', 'running', 'failed'))",
            "CHECK (handoff_status IN ('pending', 'consumed'))",
            "handoff_payload JSONB",
            "created_at TIMESTAMP WITH TIME ZONE NOT NULL",
        ):
            with self.subTest(fragment):
                self.assertIn(fragment, sql)
        self.assertNotIn("esperando", sql)

    def test_metadata_carries_the_fields_of_the_briefing(self) -> None:
        columns = {column.name for column in RfpMetadata.__table__.columns}  # type: ignore[attr-defined]
        self.assertLessEqual(
            {"client_name", "client_hq", "currency", "services_requested", "scope", "deadline", "budget_range", "departments_needed",
             "readability", "readability_note", "markdown_chars", "markdown_words", "markdown_tokens_estimated", "classification_reason"},
            columns,
        )

    def test_the_columns_of_parts_2_and_3_exist_and_are_nullable(self) -> None:
        columns = RfpDepartmentSection.__table__.columns  # type: ignore[attr-defined]
        for name in ("draft_content", "evaluation_results", "approval_status", "approver", "approved_at"):
            with self.subTest(name):
                self.assertTrue(columns[name].nullable)
        self.assertIn("CHECK (department_id IN ('seleccion', 'capacitacion', 'soporte'))", ddl("rfp_department_sections"))

    def test_the_models_load_without_fastapi(self) -> None:
        """El worker los importa: no pueden arrastrar la aplicación HTTP."""
        code = "import sys, app.modules.rfp.models; sys.exit(any(name.split('.')[0] == 'fastapi' for name in sys.modules))"
        result = subprocess.run([sys.executable, "-c", code], cwd=SERVICE_ROOT, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)


class ConstraintTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = build_engine(TEST_DATABASE_URL)
        self.addCleanup(self.engine.dispose)
        for table in RFP_TABLES:
            table.create(self.engine)

    def save(self, *rows: object) -> None:
        with Session(self.engine) as session:
            for row in rows:
                session.add(row)
                session.flush()
            session.commit()

    def new_ticket(self) -> object:
        row = ticket()
        ticket_id = row.ticket_id
        self.save(row)
        return ticket_id

    def test_a_new_ticket_is_analizando_and_queued(self) -> None:
        ticket_id = self.new_ticket()
        with Session(self.engine) as session:
            row = session.get(RfpTicket, ticket_id)
            assert row is not None
            self.assertEqual((row.status, row.pipeline_state, row.pipeline_attempts), ("analizando", "queued", 0))
            self.assertIsNone(row.handoff_status)
            self.assertIsNone(row.handoff_payload)

    def test_the_vocabularies_are_closed_in_the_database(self) -> None:
        for changes in ({"status": "esperando_aprobación"}, {"pipeline_state": "lost"}, {"last_error_cause": "texto libre"},
                        {"handoff_status": "done"}, {"pipeline_attempts": -1}):
            with self.subTest(changes), self.assertRaises(IntegrityError):
                self.save(ticket(**changes))

    def test_the_currency_can_only_be_the_one_of_the_headquarters(self) -> None:
        for hq, currency in (("España", "EUR"), ("Miami", "USD"), (None, None)):
            with self.subTest(hq=hq):
                self.save(metadata(self.new_ticket(), client_hq=hq, currency=currency))
        for hq, currency in (("España", "USD"), ("Miami", "EUR"), (None, "EUR"), ("España", None), ("Lisboa", "EUR")):
            with self.subTest(hq=hq, currency=currency), self.assertRaises(IntegrityError):
                self.save(metadata(self.new_ticket(), client_hq=hq, currency=currency))

    def test_one_section_per_department_of_an_existing_ticket(self) -> None:
        ticket_id = self.new_ticket()

        def section(**changes: object) -> RfpDepartmentSection:
            values = {"ticket_id": ticket_id, "department_id": "soporte", "key_aspects": [], "open_questions": [], "source_excerpts": []}
            return RfpDepartmentSection(**(values | changes))

        self.save(section())
        for changes in ({}, {"department_id": "legal"}, {"ticket_id": uuid4()}):
            with self.subTest(changes), self.assertRaises(IntegrityError):
                self.save(section(**changes))

    def test_a_run_needs_its_ticket_and_a_known_outcome(self) -> None:
        values = {"attempt": 1, "started_at": utc_now(), "finished_at": utc_now(), "trace": {"nodes": []}}
        ticket_id = self.new_ticket()
        self.save(RfpPipelineRun(run_id=uuid4(), ticket_id=ticket_id, outcome="completed", **values))
        with self.assertRaises(IntegrityError):
            self.save(RfpPipelineRun(run_id=uuid4(), ticket_id=ticket_id, outcome="unknown", **values))
        with self.assertRaises(IntegrityError):
            self.save(RfpPipelineRun(run_id=uuid4(), ticket_id=uuid4(), outcome="failed", **values))

    def test_init_db_does_not_create_them(self) -> None:
        """Arrancar la API contra la demo no puede crear tablas: las crea la migración, a mano."""
        engine = build_engine(TEST_DATABASE_URL)
        self.addCleanup(engine.dispose)
        init_db(engine)
        self.assertEqual([name for name in inspect(engine).get_table_names() if name.startswith("rfp_")], [])


class PendingStatementsTests(unittest.TestCase):
    def test_a_new_database_needs_everything_in_order(self) -> None:
        statements = migrate.pending_statements({}, ("anon", "service_role"))
        created = [statement.split("EXISTS ")[1].split()[0] for statement in statements if statement.startswith("CREATE TABLE")]
        self.assertEqual(created, NAMES)
        self.assertEqual(sum(statement.startswith("CREATE INDEX IF NOT EXISTS") for statement in statements), 3)
        for name in NAMES:
            with self.subTest(name):
                self.assertIn(f"ALTER TABLE {name} ENABLE ROW LEVEL SECURITY", statements)
                self.assertIn(f"REVOKE ALL ON {name} FROM PUBLIC, anon, service_role", statements)

    def test_nothing_pending_when_everything_is_in_place(self) -> None:
        self.assertEqual(migrate.pending_statements(IN_PLACE), [])

    def test_only_the_missing_pieces(self) -> None:
        no_rls = IN_PLACE | {"rfp_metadata": migrate.TableState(True, frozenset(), False, False)}
        self.assertEqual(migrate.pending_statements(no_rls), ["ALTER TABLE rfp_metadata ENABLE ROW LEVEL SECURITY"])
        granted = IN_PLACE | {"rfp_metadata": migrate.TableState(True, frozenset(), True, True)}
        self.assertEqual(migrate.pending_statements(granted, ("anon",)), ["REVOKE ALL ON rfp_metadata FROM PUBLIC, anon"])

    def test_it_only_adds_and_only_touches_its_own_tables(self) -> None:
        for statement in migrate.pending_statements({}, ("anon",)):
            with self.subTest(statement[:60]):
                self.assertTrue(statement.startswith(("CREATE TABLE IF NOT EXISTS rfp_", "CREATE INDEX IF NOT EXISTS ix_rfp_",
                                                      "ALTER TABLE rfp_", "REVOKE ALL ON rfp_")))
                for verb in ("DROP", "DELETE FROM", "INSERT", "TRUNCATE"):
                    self.assertNotIn(verb, statement)


class MigrationCommandTests(unittest.TestCase):
    def stderr_of(self, argv: list[str], settings: Settings) -> tuple[int, str]:
        with capture_logs(), mock.patch("sys.stderr") as stderr:
            code = migrate.run(argv, settings=settings)
        return code, "".join(call.args[0] for call in stderr.write.call_args_list)

    def test_only_postgresql_and_with_a_database(self) -> None:
        self.assertEqual(self.stderr_of(["--dry-run"], Settings(database_url="sqlite://"))[0], migrate.CONFIG_ERROR_EXIT)
        self.assertEqual(self.stderr_of([], Settings())[0], migrate.CONFIG_ERROR_EXIT)

    def test_the_demo_needs_an_explicit_flag(self) -> None:
        with mock.patch.object(migrate, "migrate") as applied:
            code, written = self.stderr_of(["--dry-run"], Settings(database_url=DEMO_URL))
            self.assertEqual(code, migrate.CONFIG_ERROR_EXIT)
            applied.assert_not_called()
            self.assertIn("--allow-demo", written)
            self.assertNotIn(HOST, written)
            applied.return_value = []
            with contextlib.redirect_stdout(io.StringIO()) as printed:
                self.assertEqual(migrate.run(["--allow-demo"], settings=Settings(database_url=DEMO_URL)), 0)
                self.assertEqual(migrate.run([], settings=Settings(database_url=LOCAL_URL)), 0)
            self.assertIn("Nada que migrar", printed.getvalue())

    def test_errors_name_only_the_class(self) -> None:
        failure = OperationalError("SELECT", {}, Exception(f"could not connect to {HOST}"))
        for error, expected in ((failure, migrate.DATABASE_UNAVAILABLE_EXIT), (migrate.StillGrantedError(), migrate.CONFIG_ERROR_EXIT)):
            with self.subTest(type(error).__name__), mock.patch.object(migrate, "migrate", side_effect=error):
                code, written = self.stderr_of([], Settings(database_url=LOCAL_URL))
                self.assertEqual(code, expected)
                self.assertNotIn(HOST, written)
                self.assertNotIn("probe-secret-value", written)


if __name__ == "__main__":
    unittest.main()
