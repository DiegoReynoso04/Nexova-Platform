"""Rutas de la recepción de RFPs (Hito 9, SPECS Parte M). Sin Supabase, Redis, worker ni LLM.

La cola es el `TaskQueueClient` real con un backend en memoria que no ejecuta nada: si el
`POST` dependiera del análisis, estos tests no acabarían nunca con el ticket en `queued`.
Los PDF son bytes escritos aquí; ninguno es una copia de los del enunciado.
"""

import dataclasses
import io
import tempfile
import time
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError
from sqlmodel import Session, select
from task_queue.memory import EagerBackend
from task_queue.names import RFP_INTAKE_TASK

from app.core.config import Settings
from app.modules.rfp.files import clean_filename
from app.modules.rfp.models import RFP_TABLES, RfpDepartmentSection, RfpMetadata, RfpPipelineRun, RfpSectionIteration, RfpTicket

from .support import authorize, capture_logs, make_client
from .task_queue_support import install_task_queue

URL = "/rfp/tickets"
PDF = b"%PDF-1.4\n% fixture\n%%EOF\n"


class RfpApiTestCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name) / "rfp"
        self.client = self.new_client()
        self.engine = self.client.app.state.inventory_engine  # type: ignore[attr-defined]
        for table in RFP_TABLES:
            table.create(self.engine)
        self.backend = self.install_queue()

    def new_client(self, **settings: object) -> TestClient:
        values: dict[str, object] = {"rfp_upload_dir": self.directory} | settings
        return make_client(Settings(**values))  # type: ignore[arg-type]

    def install_queue(self) -> EagerBackend:
        return install_task_queue(self.client.app, self.engine, hold=True)[2]  # type: ignore[arg-type]

    def upload(self, content: bytes = PDF, name: str = "propuesta.pdf", content_type: str = "application/pdf"):  # noqa: ANN201
        return self.client.post(URL, files={"file": (name, io.BytesIO(content), content_type)})

    def tickets(self) -> list[RfpTicket]:
        with Session(self.engine) as session:
            return list(session.exec(select(RfpTicket)).all())

    def assert_nothing_was_left(self) -> None:
        self.assertEqual(self.tickets(), [])
        self.assertEqual(list(self.directory.glob("*")) if self.directory.exists() else [], [])


class UploadTests(RfpApiTestCase):
    def test_202_with_the_ticket_and_where_to_follow_it(self) -> None:
        response = self.upload()
        self.assertEqual(response.status_code, 202, response.text)
        body = response.json()
        self.assertEqual(body, {"ticket_id": body["ticket_id"], "status": "analizando"})
        self.assertEqual(response.headers["Location"], f"{URL}/{body['ticket_id']}")
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        [ticket] = self.tickets()
        self.assertEqual(ticket.ticket_id, UUID(body["ticket_id"]))
        self.assertEqual((ticket.status, ticket.pipeline_state, ticket.original_filename), ("analizando", "queued", "propuesta.pdf"))
        self.assertEqual(ticket.raw_pdf_path, f"data/raw/rfp/{body['ticket_id']}.pdf")
        self.assertEqual([path.name for path in self.directory.iterdir()], [f"{body['ticket_id']}.pdf"])
        self.assertEqual((self.directory / f"{body['ticket_id']}.pdf").read_bytes(), PDF)

    def test_the_message_carries_only_the_ticket_id(self) -> None:
        ticket_id = self.upload().json()["ticket_id"]
        [(name, kwargs, _)] = self.backend.sent
        self.assertEqual((name, kwargs), (RFP_INTAKE_TASK, {"ticket_id": ticket_id}))

    def test_the_row_is_committed_before_the_message_is_published(self) -> None:
        seen: list[int] = []
        original = self.backend.send
        with mock.patch.object(self.backend, "send", side_effect=lambda *args: (seen.append(len(self.tickets())), original(*args))):
            self.upload()
        self.assertEqual(seen, [1])

    def test_the_request_does_not_run_the_pipeline_and_answers_at_once(self) -> None:
        """Con un worker que no procesa nada, el 202 llega igual, sin leer ni convertir el PDF."""
        started = time.monotonic()
        response = self.upload()
        elapsed = time.monotonic() - started
        self.assertEqual(response.status_code, 202)
        self.assertLess(elapsed, 2)
        detail = self.client.get(response.headers["Location"]).json()
        self.assertEqual((detail["status"], detail["pipeline"]), ("analizando", {"state": "queued", "attempts": 0, "error_cause": None, "error_at": None}))
        self.assertIsNone(detail["classification"])
        self.assertIsNone(detail["last_run"])

    def test_only_pdf_files(self) -> None:
        cases = (
            ("extensión", "propuesta.docx", "application/pdf", PDF, 415, "unsupported_file_type"),
            ("sin nombre de PDF", "propuesta", "application/pdf", PDF, 415, "unsupported_file_type"),
            ("tipo declarado", "propuesta.pdf", "text/html", PDF, 415, "unsupported_file_type"),
            ("contenido", "propuesta.pdf", "application/pdf", b"PK\x03\x04 zip", 400, "invalid_pdf"),
            ("vacío", "propuesta.pdf", "application/pdf", b"", 400, "invalid_pdf"),
            ("cabecera desplazada", "propuesta.pdf", "application/pdf", b"\n" + PDF, 400, "invalid_pdf"),
        )
        for label, name, content_type, content, status, code in cases:
            with self.subTest(label):
                response = self.upload(content, name, content_type)
                self.assertEqual((response.status_code, response.json()["code"]), (status, code))
                self.assertNotIn(name, response.text)
        self.assert_nothing_was_left()
        self.assertEqual(self.backend.sent, [])

    def test_uppercase_extension_and_octet_stream_are_accepted(self) -> None:
        self.assertEqual(self.upload(name="RFP.PDF", content_type="application/octet-stream").status_code, 202)

    def test_the_size_limit_is_max_upload_bytes(self) -> None:
        small = make_client(dataclasses.replace(self.client.app.state.settings, max_upload_bytes=1024))  # type: ignore[attr-defined]
        response = small.post(URL, files={"file": ("grande.pdf", io.BytesIO(PDF + b"0" * 2048), "application/pdf")})
        self.assertEqual((response.status_code, response.json()["code"]), (413, "file_too_large"))
        self.assert_nothing_was_left()

    def test_without_a_file(self) -> None:
        self.assertEqual(self.client.post(URL).status_code, 422)

    def test_the_client_name_never_becomes_a_path(self) -> None:
        for sent, kept in (("../../etc/rfp.pdf", "rfp.pdf"), ("C:\\docs\\rfp.pdf", "rfp.pdf"), ("a\x00b\n.pdf", "ab.pdf"), (None, "")):
            with self.subTest(sent=sent):
                self.assertEqual(clean_filename(sent), kept)
        long_name = clean_filename("x" * 400 + ".pdf")
        self.assertEqual((len(long_name), long_name[-4:]), (255, ".pdf"))


class UploadFailureTests(RfpApiTestCase):
    def test_queue_down_leaves_no_ticket_and_no_file(self) -> None:
        self.backend.fail_sending = ConnectionError("redis://:secret@redis:6379")
        response = self.upload()
        self.assertEqual((response.status_code, response.json()["code"]), (503, "task_queue_unavailable"))
        self.assertNotIn("secret", response.text)
        self.assert_nothing_was_left()

    def test_without_a_configured_queue(self) -> None:
        self.client.app.state.task_queue = None  # type: ignore[attr-defined]
        self.assertEqual(self.upload().status_code, 503)
        self.assertEqual(self.upload(name="x.txt").status_code, 415)  # el archivo se valida antes
        self.assert_nothing_was_left()

    def test_database_down_leaves_no_file(self) -> None:
        with capture_logs(), mock.patch.object(Session, "commit", side_effect=OperationalError("INSERT", {}, Exception("host"))):
            response = self.upload()
        self.assertEqual((response.status_code, response.json()["code"]), (503, "storage_unavailable"))
        self.assert_nothing_was_left()

    def test_a_disk_error_is_a_503_without_the_path(self) -> None:
        with capture_logs() as logs, mock.patch("app.modules.rfp.files.os.replace", side_effect=OSError(f"no space in {self.directory}")):
            response = self.upload()
        self.assertEqual((response.status_code, response.json()["code"]), (503, "storage_unavailable"))
        self.assertNotIn(str(self.directory), response.text + "".join(record.getMessage() for record in logs.records))
        self.assert_nothing_was_left()


class AuthTests(RfpApiTestCase):
    def test_every_route_needs_a_token(self) -> None:
        anonymous = make_client(self.client.app.state.settings, authenticated=False)  # type: ignore[attr-defined]
        self.assertEqual(anonymous.post(URL, files={"file": ("rfp.pdf", io.BytesIO(PDF), "application/pdf")}).status_code, 401)
        self.assertEqual(anonymous.get(URL).status_code, 401)
        self.assertEqual(anonymous.get(f"{URL}/{uuid4()}").status_code, 401)
        self.assert_nothing_was_left()

    def test_any_role_sees_every_ticket(self) -> None:
        """Ventas comparte la bandeja: el ticket no es de quien lo subió."""
        ticket_id = self.upload().json()["ticket_id"]
        authorize(self.client)
        self.assertEqual([item["ticket_id"] for item in self.client.get(URL).json()], [ticket_id])
        self.assertEqual(self.client.get(f"{URL}/{ticket_id}").status_code, 200)


class ReadTests(RfpApiTestCase):
    def add(self, *rows: object) -> None:
        with Session(self.engine) as session:
            for row in rows:
                session.add(row)
                session.flush()
            session.commit()

    def ticket(self, **changes: object) -> UUID:
        ticket_id = uuid4()
        self.add(RfpTicket(**({"ticket_id": ticket_id, "original_filename": "a.pdf", "raw_pdf_path": "data/raw/rfp/a.pdf"} | changes)))
        return ticket_id

    def metadata(self, ticket_id: UUID, **changes: object) -> RfpMetadata:
        return RfpMetadata(**({
            "ticket_id": ticket_id, "is_rfp": True, "classification_confidence": 0.95, "classification_reason": "Pide una propuesta.",
            "markdown_chars": 900, "markdown_words": 130, "markdown_tokens_estimated": 225,
        } | changes))

    def test_unknown_and_malformed_ids(self) -> None:
        response = self.client.get(f"{URL}/{uuid4()}")
        self.assertEqual((response.status_code, response.json()["code"]), (404, "rfp_ticket_not_found"))
        self.assertEqual(self.client.get(f"{URL}/no-es-un-uuid").status_code, 422)

    def test_the_list_is_newest_first_and_limited(self) -> None:
        now = datetime.now(UTC)
        ids = [self.ticket(original_filename=f"{index}.pdf", created_at=now - timedelta(minutes=index)) for index in range(3)]
        self.assertEqual([item["ticket_id"] for item in self.client.get(URL).json()], [str(ticket_id) for ticket_id in ids])
        self.assertEqual(len(self.client.get(URL, params={"limit": 2}).json()), 2)
        for limit in (0, 201):
            with self.subTest(limit=limit):
                self.assertEqual(self.client.get(URL, params={"limit": limit}).status_code, 422)

    def test_a_discarded_ticket_shows_the_reason_and_no_metadata(self) -> None:
        ticket_id = self.ticket(status="descartado", pipeline_state=None)
        self.add(self.metadata(ticket_id, is_rfp=False, classification_reason="Es la oferta comercial de un proveedor.",
                               readability_note="Sin calcular."))
        detail = self.client.get(f"{URL}/{ticket_id}").json()
        self.assertEqual(detail["status"], "descartado")
        self.assertEqual(detail["classification"], {"is_rfp": False, "confidence": 0.95, "reason": "Es la oferta comercial de un proveedor."})
        self.assertIsNone(detail["metadata"])
        self.assertIsNone(detail["summary"])
        self.assertEqual(detail["department_sections"], [])

    def test_a_failed_pipeline_shows_the_cause_but_not_the_class(self) -> None:
        ticket_id = self.ticket(pipeline_state="failed", pipeline_attempts=4, last_error_class="SecretProviderError",
                                last_error_cause="rate_limited", last_error_at=datetime.now(UTC))
        response = self.client.get(f"{URL}/{ticket_id}")
        self.assertEqual(response.json()["status"], "analizando")
        self.assertEqual(response.json()["pipeline"]["state"], "failed")
        self.assertEqual(response.json()["pipeline"]["error_cause"], "rate_limited")
        self.assertNotIn("SecretProviderError", response.text)

    def test_a_complete_analysis(self) -> None:
        summary = {
            "overview": "Dos líneas de trabajo.",
            "workstreams": [{"department_id": "soporte", "name": "Customer Support (outsourcing)", "owner": "Roberto Díaz",
                             "request": "Confirmar la dotación.", "asks": ["¿Qué turnos?"]}],
            "open_questions": ["¿Qué presupuesto hay?"], "conflicts": [], "unmapped_requests": [],
        }
        payload = {"contract_version": "1.0", "metadata": {}, "departments": [], **summary}
        ticket_id = self.ticket(status="analisis_completo", pipeline_state=None, rfp_id="X-1", handoff_status="pending", handoff_payload=payload)
        section = {"key_aspects": [{"aspect": "agentes", "label": "Dotación de agentes", "value": "doce agentes", "source_ids": ["F2"]}],
                   "open_questions": ["¿Qué SLA?"], "source_excerpts": [{"id": "F2", "start": 10, "end": 40, "preview": "doce agentes"}]}
        now = datetime.now(UTC)
        self.add(
            self.metadata(ticket_id, client_name="Acme", client_hq="Miami", currency="USD", departments_needed=["soporte", "seleccion"],
                          services_requested=["soporte"], scope=["24/7"], deadline="by Friday",
                          readability={"flesch_kincaid_grade": 8.1, "gunning_fog": 9.0, "flesch_reading_ease": 60.5}),
            RfpDepartmentSection(ticket_id=ticket_id, department_id="soporte", **section),
            RfpDepartmentSection(ticket_id=ticket_id, department_id="seleccion", **section),
            RfpPipelineRun(run_id=uuid4(), ticket_id=ticket_id, attempt=1, outcome="completed", started_at=now, finished_at=now, trace={
                "nodes": [{"name": "convert", "duration_ms": 12, "ok": True, "extra": "fuera"}], "departments": ["soporte"], "llm_calls": 5,
                "errors": [{"class": "InternalClass"}],
            }),
        )
        response = self.client.get(f"{URL}/{ticket_id}")
        detail = response.json()
        self.assertEqual((detail["status"], detail["rfp_id"], detail["handoff_status"]), ("analisis_completo", "X-1", "pending"))
        self.assertEqual((detail["metadata"]["client_hq"], detail["metadata"]["currency"]), ("Miami", "USD"))
        self.assertEqual([item["department_id"] for item in detail["department_sections"]], ["seleccion", "soporte"])  # orden del BRIEFING
        self.assertEqual([item["owner"] for item in detail["department_sections"]], ["Javier Almeida", "Roberto Díaz"])
        self.assertEqual(detail["summary"], summary)
        self.assertEqual(detail["document"]["readability"]["gunning_fog"], 9.0)
        self.assertEqual(detail["last_run"]["nodes"], [{"name": "convert", "duration_ms": 12, "ok": True}])
        self.assertEqual(detail["last_run"]["llm_calls"], 5)
        self.assertNotIn("InternalClass", response.text)
        [item] = self.client.get(URL).json()
        self.assertEqual((item["client_name"], item["departments"]), ("Acme", ["seleccion", "soporte"]))

    # --- La respuesta (Parte 2) ---------------------------------------------------------------------------

    EVALUATION = {
        "department_id": "soporte",
        "readability": {"pass": True, "score": 71.2, "details": "Fernández Huerta 71,2"},
        "relevance": {"pass": True, "missing_aspects": []},
        "compliance": {"pass": False, "rule_ids": ["support-sla-24h"], "violations": ["Falta el SLA de respuesta de 24 horas."],
                       "checked_rule_ids": ["support-sla-24h"]},
        "overall_pass": False,
        "feedback_for_generator": "- Falta el SLA de respuesta de 24 horas.",
    }

    def section(self, ticket_id: UUID, **fields: object) -> RfpDepartmentSection:
        return RfpDepartmentSection(ticket_id=ticket_id, department_id="soporte", key_aspects=[], open_questions=[], source_excerpts=[], **fields)

    def test_a_ticket_in_evaluation_shows_each_draft_with_its_evaluation(self) -> None:
        ticket_id = self.ticket(status="analisis_completo", response_status="en_evaluacion", handoff_status="consumed", pipeline_state="running")
        now = datetime.now(UTC)
        self.add(self.section(ticket_id, section_status="generating", iteration=2, draft_content="Borrador <b>1</b>", evaluation_results=self.EVALUATION),
                 *(RfpPipelineRun(run_id=uuid4(), ticket_id=ticket_id, attempt=1, outcome=outcome, started_at=now + timedelta(minutes=minute),
                                  finished_at=now, pipeline=pipeline, trace={"llm_calls": minute})
                   for minute, pipeline, outcome in ((5, "rfp_intake", "completed"), (6, "rfp_response", "failed"))))
        detail = self.client.get(f"{URL}/{ticket_id}").json()
        # El estado que se publica es el de la Parte 2, no el de la columna de la Parte 1.
        self.assertEqual((detail["status"], detail["handoff_status"], detail["handoff_p3_status"]), ("en_evaluacion", "consumed", None))
        draft = detail["department_sections"][0]["draft"]
        self.assertEqual((draft["section_status"], draft["iteration"], draft["max_iterations"], draft["content"]),
                         ("generating", 2, 3, "Borrador <b>1</b>"))
        self.assertEqual(draft["evaluation"], self.EVALUATION)
        self.assertEqual((detail["last_run"]["llm_calls"], detail["last_response_run"]["llm_calls"]), (5, 6))
        [item] = self.client.get(URL).json()
        self.assertEqual((item["status"], item["handoff_p3_status"]), ("en_evaluacion", None))

    def test_a_section_without_a_draft_says_nothing_about_it(self) -> None:
        ticket_id = self.ticket(status="analisis_completo")
        self.add(self.section(ticket_id))
        detail = self.client.get(f"{URL}/{ticket_id}").json()
        self.assertIsNone(detail["department_sections"][0]["draft"])
        self.assertIsNone(detail["last_response_run"])
        self.assertEqual(self.client.get(f"{URL}/{ticket_id}/iterations").json(), [])

    def test_the_iterations_come_in_order(self) -> None:
        ticket_id = self.ticket(status="analisis_completo", response_status="needs_human_review", handoff_p3_status="ready")
        self.add(self.section(ticket_id, section_status="needs_human_review", iteration=2, draft_content="Dos", evaluation_results=self.EVALUATION))
        self.add(*(RfpSectionIteration(ticket_id=ticket_id, department_id="soporte", iteration=number, run_id=uuid4(), draft_content=text,
                                       sources=["service-lines › Soporte"], evaluation_results=self.EVALUATION, overall_pass=False,
                                       duration_ms=900, llm_calls=2) for number, text in ((2, "Dos"), (1, "Uno"))))
        response = self.client.get(f"{URL}/{ticket_id}/iterations")
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual([(item["iteration"], item["draft_content"]) for item in response.json()], [(1, "Uno"), (2, "Dos")])
        self.assertEqual(response.json()[0]["evaluation"], self.EVALUATION)
        self.assertEqual(self.client.get(f"{URL}/{ticket_id}").json()["handoff_p3_status"], "ready")

    def test_the_iterations_need_a_session_and_a_ticket(self) -> None:
        self.assertEqual(self.client.get(f"{URL}/{uuid4()}/iterations").json()["code"], "rfp_ticket_not_found")
        self.client.headers.pop("Authorization", None)
        self.assertEqual(self.client.get(f"{URL}/{uuid4()}/iterations").status_code, 401)


if __name__ == "__main__":
    unittest.main()
