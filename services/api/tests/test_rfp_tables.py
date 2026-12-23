"""Tablas `rfp_*` y su migración (Hito 9, Partes 1 y 2).

Ningún test conecta con Supabase: el DDL se compila con el dialecto de PostgreSQL y las
restricciones se prueban en SQLite. La migración real se prueba aparte, en un PostgreSQL
local efímero (docs/rfp/review.es.md y docs/rfp/response-review.es.md).
"""

import contextlib
import io
import subprocess
import sys
import unittest
from dataclasses import replace
from unittest import mock
from uuid import uuid4

from nexova_shared.rfp import TicketStatus
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.schema import CreateTable
from sqlmodel import Session

from app.core.config import Settings
from app.modules.inventory.database import build_engine, init_db
from app.modules.inventory.models import utc_now
from app.modules.rfp import migrate
from app.modules.rfp.models import (
    RFP_TABLES,
    RfpDepartmentSection,
    RfpMetadata,
    RfpPipelineRun,
    RfpSectionIteration,
    RfpTicket,
)

from .support import SERVICE_ROOT, TEST_DATABASE_URL, capture_logs

HOST = "db.example.invalid"
DEMO_URL = f"postgresql://probeuser:probe-secret-value@{HOST}:6543/postgres"
LOCAL_URL = "postgresql://probeuser:probe-secret-value@127.0.0.1:5432/rfp_test"
NAMES = ["rfp_tickets", "rfp_metadata", "rfp_department_sections", "rfp_pipeline_runs", "rfp_section_iterations"]
IN_PLACE = {
    table.name: migrate.TableState(True, frozenset(column.name for column in table.columns),
                                   frozenset(str(index.name) for index in table.indexes), True, False,
                                   frozenset(TicketStatus) if table.name == "rfp_tickets" else frozenset())
    for table in RFP_TABLES
}
PART_1_STATUSES = frozenset({"analizando", "descartado", "analisis_completo"})
WIDEN = ("ALTER TABLE rfp_tickets DROP CONSTRAINT IF EXISTS ck_rfp_tickets_status, ADD CONSTRAINT ck_rfp_tickets_status CHECK "
         "(status IN ('analizando', 'descartado', 'analisis_completo', 'generando_borrador', 'en_evaluacion', 'needs_human_review'))")
COPY_AND_DROP = ["UPDATE rfp_tickets SET status = response_status WHERE response_status IS NOT NULL",
                 "ALTER TABLE rfp_tickets DROP COLUMN response_status"]
# Lo que la Parte 2 añade a las tablas de la Parte 1.
PART_2_COLUMNS = {
    "rfp_tickets": {"handoff_p3_status", "handoff_p3_payload"},
    "rfp_department_sections": {"iteration", "section_status", "updated_at"},
    "rfp_pipeline_runs": {"pipeline"},
}
PART_1 = {
    name: replace(state, columns=state.columns - PART_2_COLUMNS.get(name, set()), statuses=state.statuses & PART_1_STATUSES)
    for name, state in IN_PLACE.items() if name != "rfp_section_iterations"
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
    def test_the_tables_in_creation_order(self) -> None:
        self.assertEqual([table.name for table in RFP_TABLES], NAMES)

    def test_business_and_technical_state_are_separate_columns(self) -> None:
        sql = ddl("rfp_tickets")
        for fragment in (
            "ticket_id UUID NOT NULL",
            "CHECK (status IN ('analizando', 'descartado', 'analisis_completo', 'generando_borrador', 'en_evaluacion', 'needs_human_review'))",
            "CHECK (pipeline_state IN ('queued', 'running', 'failed'))",
            "CHECK (handoff_status IN ('pending', 'consumed'))",
            "CHECK (handoff_p3_status IN ('ready', 'consumed'))",
            "handoff_payload JSONB",
            "created_at TIMESTAMP WITH TIME ZONE NOT NULL",
        ):
            with self.subTest(fragment):
                self.assertIn(fragment, sql)
        for part_3 in ("esperando", "terminado"):
            self.assertNotIn(part_3, sql)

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

    def test_the_business_status_has_one_column(self) -> None:
        columns = {column.name for column in RfpTicket.__table__.columns if column.name.endswith("status")}  # type: ignore[attr-defined]
        self.assertEqual(columns, {"status", "handoff_status", "handoff_p3_status"})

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
                        {"handoff_status": "done"}, {"pipeline_attempts": -1},
                        {"status": "terminado"}, {"handoff_p3_status": "approved"}):
            with self.subTest(changes), self.assertRaises(IntegrityError):
                self.save(ticket(**changes))
        for status in TicketStatus:
            with self.subTest(status):
                self.save(ticket(status=status))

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
        for changes in ({}, {"department_id": "legal"}, {"ticket_id": uuid4()},
                        {"department_id": "seleccion", "section_status": "approved"}, {"department_id": "seleccion", "iteration": 0}):
            with self.subTest(changes), self.assertRaises(IntegrityError):
                self.save(section(**changes))

    def test_an_iteration_belongs_to_a_section_and_is_unique(self) -> None:
        ticket_id = self.new_ticket()
        self.save(RfpDepartmentSection(ticket_id=ticket_id, department_id="soporte", key_aspects=[], open_questions=[], source_excerpts=[]))

        def iteration(**changes: object) -> RfpSectionIteration:
            values: dict[str, object] = {
                "ticket_id": ticket_id, "department_id": "soporte", "iteration": 1, "run_id": uuid4(), "draft_content": "Texto",
                "sources": [], "evaluation_results": {"overall_pass": False}, "overall_pass": False, "duration_ms": 1, "llm_calls": 2,
            }
            return RfpSectionIteration(**(values | changes))

        self.save(iteration(), iteration(iteration=2))
        for changes in ({}, {"iteration": 0}, {"iteration": 3, "department_id": "seleccion"}):
            with self.subTest(changes), self.assertRaises(IntegrityError):
                self.save(iteration(**changes))

    def test_a_run_without_a_pipeline_is_from_the_intake(self) -> None:
        ticket_id, run_id = self.new_ticket(), uuid4()
        values = {"attempt": 1, "started_at": utc_now(), "finished_at": utc_now(), "trace": {}, "outcome": "completed"}
        self.save(RfpPipelineRun(run_id=run_id, ticket_id=ticket_id, **values))
        with Session(self.engine) as session:
            row = session.get(RfpPipelineRun, run_id)
            assert row is not None
            self.assertEqual(row.pipeline, "rfp_intake")
        with self.assertRaises(IntegrityError):
            self.save(RfpPipelineRun(run_id=uuid4(), ticket_id=ticket_id, pipeline="otro", **values))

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
        no_rls = IN_PLACE | {"rfp_metadata": replace(IN_PLACE["rfp_metadata"], row_level_security=False)}
        self.assertEqual(migrate.pending_statements(no_rls), ["ALTER TABLE rfp_metadata ENABLE ROW LEVEL SECURITY"])
        granted = IN_PLACE | {"rfp_metadata": replace(IN_PLACE["rfp_metadata"], granted=True)}
        self.assertEqual(migrate.pending_statements(granted, ("anon",)), ["REVOKE ALL ON rfp_metadata FROM PUBLIC, anon"])

    def test_a_part_1_database_gets_the_new_columns_the_new_statuses_and_the_new_table(self) -> None:
        statements = migrate.pending_statements(PART_1, ("anon",))
        added = [statement for statement in statements if " ADD COLUMN IF NOT EXISTS " in statement]
        self.assertEqual({(statement.split()[2], statement.split()[8]) for statement in added},
                         {(table, name) for table, names in PART_2_COLUMNS.items() for name in names})
        self.assertIn("ALTER TABLE rfp_tickets ADD COLUMN IF NOT EXISTS handoff_p3_status VARCHAR(32) "
                      "CONSTRAINT ck_rfp_tickets_handoff_p3_status CHECK (handoff_p3_status IN ('ready', 'consumed'))", added)
        self.assertIn("ALTER TABLE rfp_pipeline_runs ADD COLUMN IF NOT EXISTS pipeline VARCHAR(32) DEFAULT 'rfp_intake' NOT NULL "
                      "CONSTRAINT ck_rfp_pipeline_runs_pipeline CHECK (pipeline IN ('rfp_intake', 'rfp_response'))", added)
        self.assertIn(WIDEN, statements)
        self.assertEqual([statement.split("(")[0].strip() for statement in statements if statement not in [*added, WIDEN]], [
            "CREATE TABLE IF NOT EXISTS rfp_section_iterations",
            "ALTER TABLE rfp_section_iterations ENABLE ROW LEVEL SECURITY",
            "REVOKE ALL ON rfp_section_iterations FROM PUBLIC, anon",
        ])

    def test_the_old_column_is_copied_before_it_is_dropped(self) -> None:
        columns = IN_PLACE["rfp_tickets"].columns | {"response_status"}
        old = replace(IN_PLACE["rfp_tickets"], columns=columns, statuses=PART_1_STATUSES)
        self.assertEqual(migrate.pending_statements(IN_PLACE | {"rfp_tickets": old}), [WIDEN, *COPY_AND_DROP])
        halfway = replace(old, statuses=frozenset(TicketStatus))
        self.assertEqual(migrate.pending_statements(IN_PLACE | {"rfp_tickets": halfway}), COPY_AND_DROP)

    def test_a_check_that_already_admits_more_is_left_alone(self) -> None:
        wider = replace(IN_PLACE["rfp_tickets"], statuses=frozenset({*TicketStatus, "otro"}))
        self.assertEqual(migrate.pending_statements(IN_PLACE | {"rfp_tickets": wider}), [])

    def test_the_rest_only_adds_and_only_touches_its_own_tables(self) -> None:
        statements = [*migrate.pending_statements({}, ("anon",)), *migrate.pending_statements(PART_1, ("anon",))]
        for statement in (item for item in statements if item != WIDEN):
            with self.subTest(statement[:60]):
                self.assertTrue(statement.startswith(("CREATE TABLE IF NOT EXISTS rfp_", "CREATE INDEX IF NOT EXISTS ix_rfp_",
                                                      "ALTER TABLE rfp_", "REVOKE ALL ON rfp_")))
                for verb in ("DROP", "DELETE FROM", "INSERT", "TRUNCATE", "UPDATE ", "ALTER COLUMN", "ADD CONSTRAINT"):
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
