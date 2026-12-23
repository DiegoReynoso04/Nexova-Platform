"""La corrida de la respuesta (Hito 9, Parte 2): quién se queda el ticket, estado técnico, reintentos y trace.

    services/api/.venv/Scripts/python -m pytest tests/pipelines/test_rfp_response_runner.py -W error
"""

import importlib.util
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import httpx
import pytest
from app.modules.rfp.models import RfpTicket, utc_now
from billiard.exceptions import SoftTimeLimitExceeded
from openai import AuthenticationError, RateLimitError
from rfp_intake.runner import SKIPPED, Analyser
from rfp_intake.store import STALE_AFTER_SECONDS, NotReprocessableError, TicketStore
from rfp_response.runner import Responder, ResponseFailedError
from rfp_response.store import ResponseStore
from rfp_response_support import (CAPACITACION, CLIENT, GOOD_BODY, SELECCION, SOPORTE, TICKET, add_ticket, draft, file_engine, good_answers,
                                  handoff, read_iterations, read_section, read_ticket)
from rfp_support import FORMAL_RFP, ScriptedModel
from sqlmodel import Session
from test_rfp_graph import ANSWERS

ROOT = Path(__file__).resolve().parents[2]
REQUEST = httpx.Request("POST", "https://gateway.secreto.example/v1/chat/completions")


def provider_error(kind, status: int, headers: dict | None = None):
    return kind("cuerpo del proveedor con sk-secreto", response=httpx.Response(status, request=REQUEST, headers=headers or {}), body=None)


@pytest.fixture
def engine(tmp_path):
    engine = file_engine(tmp_path / "rfp.db")
    yield engine
    engine.dispose()


def respond(engine, answers=None, *, task_id="task-1", retries_left=True, model=None, **options):
    model = model or ScriptedModel(answers if answers is not None else good_answers(SOPORTE))
    return Responder(ResponseStore(engine), model, lambda _question: [], **options).process(TICKET, task_id=task_id, retries_left=retries_left)


# --- Quién se queda el ticket --------------------------------------------------------------------------------


def test_only_one_run_can_take_the_ticket(engine):
    """El mismo mensaje publicado dos veces: la segunda corrida no hace nada."""
    add_ticket(engine, handoff(SOPORTE))
    store = ResponseStore(engine)
    assert store.claim_response(TICKET, "task-1") is not None
    ticket = read_ticket(engine)
    assert (ticket.response_status, ticket.handoff_status, ticket.pipeline_state) == ("generando_borrador", "consumed", "running")
    assert store.claim_response(TICKET, "task-2") is None
    assert read_ticket(engine).pipeline_task_id == "task-1"


@pytest.mark.parametrize("fields", [
    {"status": "analizando", "handoff_status": None},
    {"status": "descartado", "handoff_status": None, "pipeline_state": None},
    {"handoff_status": "consumed"},
    {"pipeline_state": None},  # de antes de la Parte 2: solo entra con el script
    {"handoff_status": "consumed", "response_status": "en_evaluacion", "handoff_p3_status": "ready"},
    {"handoff_status": "consumed", "response_status": "needs_human_review", "handoff_p3_status": "ready"},
])
def test_a_ticket_that_is_not_waiting_is_left_alone(engine, fields):
    add_ticket(engine, handoff(SOPORTE), **fields)
    before = read_ticket(engine).model_dump(warnings=False)
    assert respond(engine, {}) == SKIPPED
    assert read_ticket(engine).model_dump(warnings=False) == before


def test_a_missing_ticket_or_one_without_departments_is_left_alone(engine):
    assert respond(engine, {}) == SKIPPED
    add_ticket(engine, handoff())
    assert respond(engine, {}) == SKIPPED


def test_a_redelivery_of_the_same_task_continues(engine):
    add_ticket(engine, handoff(SOPORTE))
    ResponseStore(engine).claim_response(TICKET, "task-1")
    assert respond(engine, task_id="task-1") == "completed"
    assert read_ticket(engine).pipeline_attempts == 2


def test_a_run_that_lost_the_ticket_stops_writing(engine):
    add_ticket(engine, handoff(SOPORTE))
    store = ResponseStore(engine)

    def stolen(_request):
        store.claim_response(TICKET, "task-1")  # la misma tarea, reentregada: ahora la dueña es otra corrida
        return '{"body": "Texto de la corrida vieja."}'

    assert respond(engine, {"generate_soporte": stolen}) == SKIPPED
    assert read_section(engine, SOPORTE).draft_content is None
    assert read_iterations(engine, SOPORTE) == []


# --- Fallos ---------------------------------------------------------------------------------------------------------


def test_a_transient_failure_waits_for_its_retry_without_a_new_business_status(engine):
    add_ticket(engine, handoff(SOPORTE))
    with pytest.raises(ResponseFailedError) as caught:
        respond(engine, {"generate_soporte": provider_error(RateLimitError, 429, {"retry-after": "30"})})
    assert (caught.value.transient, caught.value.retry_after) == (True, 30)
    assert "secreto" not in str(caught.value)
    ticket = read_ticket(engine)
    assert (ticket.status, ticket.response_status, ticket.pipeline_state, ticket.last_error_cause) == (
        "analisis_completo", "generando_borrador", "queued", "rate_limited")
    assert respond(engine) == "completed"
    ticket = read_ticket(engine)
    assert (ticket.pipeline_attempts, ticket.pipeline_state, ticket.last_error_cause) == (2, None, None)
    # El fallo técnico no gasta una iteración.
    assert read_section(engine, SOPORTE).iteration == 1


def test_the_last_or_a_permanent_failure_is_definitive_and_can_be_relaunched(engine):
    add_ticket(engine, handoff(SOPORTE))
    for error, retries_left in ((provider_error(RateLimitError, 429), False), (provider_error(AuthenticationError, 401), True)):
        with pytest.raises(ResponseFailedError):
            respond(engine, {"generate_soporte": error}, retries_left=retries_left)
        assert read_ticket(engine).pipeline_state == "failed"
        ResponseStore(engine).queue_response(TICKET)
        assert read_ticket(engine).pipeline_state == "queued"
    assert respond(engine) == "completed"


def test_the_soft_time_limit_reaches_the_queue(engine):
    add_ticket(engine, handoff(SOPORTE))
    with pytest.raises(SoftTimeLimitExceeded):
        respond(engine, {"generate_soporte": SoftTimeLimitExceeded()})
    ticket = read_ticket(engine)
    assert (ticket.pipeline_state, ticket.last_error_cause) == ("failed", "time_limit")


def test_a_run_that_died_becomes_failed_and_can_be_relaunched(engine):
    started = utc_now() - timedelta(seconds=STALE_AFTER_SECONDS + 60)
    add_ticket(engine, handoff(SOPORTE), response_status="en_evaluacion", handoff_status="consumed", pipeline_state="running",
               pipeline_task_id="muerta", pipeline_run_id=uuid4(), pipeline_started_at=started)
    assert ResponseStore(engine).recover_stale() == [TICKET]
    ticket = read_ticket(engine)
    assert (ticket.response_status, ticket.pipeline_state, ticket.last_error_cause) == ("en_evaluacion", "failed", "stale")
    ResponseStore(engine).queue_response(TICKET)
    assert respond(engine) == "completed"


# --- Trace -------------------------------------------------------------------------------------------------------------


def test_the_trace_tells_the_story_of_each_section(engine):
    add_ticket(engine, handoff(SELECCION, SOPORTE))
    fast = GOOD_BODY[SELECCION].replace("nunca será inferior a 15 días hábiles", "será en 10 días hábiles")
    respond(engine, good_answers(SELECCION, SOPORTE) | {"generate_seleccion": [draft(SELECCION, fast), draft(SELECCION)]})
    [run] = ResponseStore(engine).runs(TICKET)
    assert (run.pipeline, run.outcome, run.attempt) == ("rfp_response", "completed", 1)
    trace = run.trace
    assert (trace["departments"], trace["llm_calls"], trace["errors"]) == (["seleccion", "soporte"], 6, {})
    assert trace["llm_calls_by_agent"] == {"generate_seleccion": 2, "relevance_seleccion": 2, "generate_soporte": 1, "relevance_soporte": 1}
    steps = [(node["name"], node.get("iteration"), node.get("pass")) for node in trace["nodes"] if node.get("department") == "seleccion"]
    assert steps[:2] == [("retrieve_policies", None, None), ("generate_seleccion", 1, None)]
    assert sorted(steps[2:5]) == [("compliance", 1, False), ("readability", 1, True), ("relevance", 1, True)]
    assert steps[5:7] == [("merge_evaluation", 1, False), ("generate_seleccion", 2, None)]
    assert steps[-1] == ("merge_evaluation", 2, True)
    assert [node["name"] for node in trace["nodes"]][:2] == ["load_handoff", "assign"]
    assert trace["nodes"][-1]["name"] == "synthesize_p3"
    for content in (CLIENT, "almacén", "Nexova", "15 días"):
        assert content not in str(trace)


def test_the_trace_marks_the_section_that_failed(engine):
    add_ticket(engine, handoff(SELECCION, SOPORTE))
    with pytest.raises(ResponseFailedError):
        respond(engine, good_answers(SELECCION, SOPORTE) | {"generate_seleccion": provider_error(RateLimitError, 429)})
    trace = ResponseStore(engine).runs(TICKET)[0].trace
    results = {node["name"]: node["ok"] for node in trace["nodes"] if node["name"].startswith("section_")}
    assert results == {"section_seleccion": False, "section_soporte": True}
    assert trace["errors"]["RateLimitError"] >= 1 and "secreto" not in str(trace)


# --- Desde la Parte 1 ------------------------------------------------------------------------------------------------------


def test_a_finished_analysis_leaves_the_ticket_queued_for_the_response(engine, tmp_path):
    """La unión de las dos partes: el handoff que guarda el análisis de verdad es el que consume la respuesta."""
    ticket_id: UUID = TICKET
    with Session(engine) as session:
        session.add(RfpTicket(ticket_id=ticket_id, original_filename="rfp.pdf", raw_pdf_path="x"))
        session.commit()
    analyser = type("WithText", (Analyser,), {"_read": lambda self, _ticket_id: FORMAL_RFP})(TicketStore(engine), tmp_path, ScriptedModel(ANSWERS))
    assert analyser.process(ticket_id, task_id="a", retries_left=True) == "completed"
    ticket = read_ticket(engine)
    assert (ticket.status, ticket.pipeline_state, ticket.response_status) == ("analisis_completo", "queued", None)
    store = ResponseStore(engine)
    assert store.is_queued(ticket_id) is True
    # Con los mismos departamentos que decidió el análisis, aunque sus borradores no pasen.
    answers = good_answers(SELECCION, CAPACITACION)
    assert respond(engine, answers, max_iterations=1) == "completed"
    assert [item["department_id"] for item in read_ticket(engine).handoff_p3_payload["departments"]] == ["seleccion", "capacitacion"]
    assert store.is_queued(ticket_id) is False


def test_a_message_that_cannot_be_published_is_a_visible_failure(engine):
    add_ticket(engine, handoff(SOPORTE))
    store = ResponseStore(engine)
    store.launch_failed(TICKET, "OperationalError")
    ticket = read_ticket(engine)
    assert (ticket.pipeline_state, ticket.last_error_class, ticket.response_status) == ("failed", "OperationalError", None)
    store.queue_response(TICKET)
    assert respond(engine) == "completed"


def test_an_old_ticket_enters_only_when_someone_queues_it(engine):
    add_ticket(engine, handoff(SOPORTE), pipeline_state=None)
    store = ResponseStore(engine)
    assert store.is_queued(TICKET) is False
    store.queue_response(TICKET)
    assert respond(engine) == "completed"
    with pytest.raises(NotReprocessableError, match="terminada"):
        store.queue_response(TICKET)


@pytest.mark.parametrize(("fields", "departments"), [
    ({"status": "analizando", "handoff_status": None}, [SOPORTE]),
    ({"status": "descartado", "handoff_status": None, "pipeline_state": None}, [SOPORTE]),
    ({"pipeline_state": "running", "pipeline_task_id": "x", "pipeline_started_at": utc_now()}, [SOPORTE]),
    ({"pipeline_state": None}, []),
])
def test_what_cannot_be_queued_says_why(engine, fields, departments):
    add_ticket(engine, handoff(*departments), **fields)
    with pytest.raises(NotReprocessableError):
        ResponseStore(engine).queue_response(TICKET)


# --- El script -----------------------------------------------------------------------------------------------------------------


@pytest.fixture
def script():
    spec = importlib.util.spec_from_file_location("rfp_tickets_script", ROOT / "scripts" / "rfp_tickets.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_script_queues_the_response_of_an_old_ticket(engine, script, capsys):
    add_ticket(engine, handoff(SOPORTE), pipeline_state=None)
    store, sent = ResponseStore(engine), []
    queue = SimpleNamespace(submit=lambda name, kwargs, owner_id: sent.append((name, kwargs)) or SimpleNamespace(task_id="nueva"))
    assert script.respond(store, TICKET, queue=queue) == 0
    assert sent == [("task_queue.rfp_response", {"ticket_id": str(TICKET)})]
    assert respond(engine) == "completed"
    assert script.respond(store, TICKET, queue=queue) == 1
    assert "la respuesta ya está terminada" in capsys.readouterr().out and len(sent) == 1


def test_the_script_runs_it_here_with_a_lower_limit_and_shows_the_cycle(engine, script, capsys):
    add_ticket(engine, handoff(SOPORTE), pipeline_state=None)
    store = ResponseStore(engine)
    body = GOOD_BODY[SOPORTE].replace("SLA de respuesta de 24 horas", "servicio rápido")
    responder = Responder(store, ScriptedModel(good_answers(SOPORTE) | {"generate_soporte": draft(SOPORTE, body)}), lambda _question: [], 1)
    assert script.respond(store, TICKET, responder=responder) == 0
    assert script.list_tickets(store, 5) == 0
    assert script.show_ticket(store, TICKET) == 0
    printed = capsys.readouterr().out
    assert "needs_human_review" in printed and "generate_soporte" in printed and "support-sla-24h" in printed
    assert "iteración 1, no pasa" in printed
    assert "Almendra" not in printed and "Nexova" not in printed


def test_the_script_reports_a_failure_without_its_message(engine, script, capsys):
    add_ticket(engine, handoff(SOPORTE), pipeline_state=None)
    store = ResponseStore(engine)
    responder = Responder(store, ScriptedModel({"generate_soporte": provider_error(AuthenticationError, 401)}), lambda _question: [])
    assert script.respond(store, TICKET, responder=responder) == 1
    printed = capsys.readouterr().out
    assert "causa: config" in printed and "secreto" not in printed
    assert read_ticket(engine).pipeline_state == "failed"


def test_the_limit_can_only_be_lowered_inline(script):
    for arguments in (["--max-iterations", "1"], ["--inline", "--max-iterations", "4"]):
        with pytest.raises(SystemExit):
            script.main(["respond", str(TICKET), *arguments])
