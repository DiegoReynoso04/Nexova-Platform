"""Pipeline de RFPs (Hito 9): estado técnico, reintentos, tickets atascados, trace y script de reproceso.

Con el venv de `services/api`, sin red, sin modelo y sin Supabase (SQLite en memoria):

    services/api/.venv/Scripts/python -m pytest tests/pipelines/test_rfp_runner.py -W error
"""

import importlib.util
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

import httpx
import pytest
from app.modules.inventory.database import build_engine
from app.modules.rfp.models import RFP_TABLES, RfpMetadata, RfpPipelineRun, RfpTicket, utc_now
from billiard.exceptions import SoftTimeLimitExceeded
from openai import APITimeoutError, AuthenticationError, RateLimitError
from rfp_intake.runner import SKIPPED, Analyser, AnalysisFailedError
from rfp_intake.store import STALE_AFTER_SECONDS, NotReprocessableError, TicketStore
from rfp_response.store import ResponseStore
from rfp_support import FORMAL_RFP, ScriptedModel, make_pdf
from sqlmodel import Session, select
from test_rfp_graph import ANSWERS

ROOT = Path(__file__).resolve().parents[2]
REQUEST = httpx.Request("POST", "https://gateway.secreto.example/v1/chat/completions")
DISCARD = {"classify": {"is_rfp": False, "confidence": 0.95, "reason": "Un proveedor ofrece sus servicios."}}


def provider_error(kind, status: int, headers: dict | None = None):
    return kind("cuerpo del proveedor con sk-secreto", response=httpx.Response(status, request=REQUEST, headers=headers or {}), body=None)


def failing(error: Exception):
    def answer(_request):
        raise error
    return answer


@pytest.fixture
def engine():
    engine = build_engine("sqlite://")
    for table in RFP_TABLES:
        table.create(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def new_ticket(engine, tmp_path):
    def create(pdf: bytes | None = None, **fields) -> UUID:
        ticket_id = uuid4()
        (tmp_path / f"{ticket_id}.pdf").write_bytes(pdf or make_pdf(["Hello, we would like a proposal for a training workshop."]))
        with Session(engine) as session:
            session.add(RfpTicket(ticket_id=ticket_id, original_filename="rfp.pdf", raw_pdf_path="x", **fields))
            session.commit()
        return ticket_id
    return create


def read(engine, ticket_id: UUID) -> RfpTicket:
    with Session(engine) as session:
        ticket = session.get(RfpTicket, ticket_id)
        session.expunge_all()
        return ticket


def runs(engine, ticket_id: UUID) -> list[RfpPipelineRun]:
    return TicketStore(engine).runs(ticket_id)


def analyse(engine, tmp_path, ticket_id, answers, *, task_id="task-1", retries_left=True, text: str | None = None) -> str:
    analyser = Analyser(TicketStore(engine), tmp_path, ScriptedModel(answers))
    if text is not None:
        analyser = type("WithText", (Analyser,), {"_read": lambda self, _ticket_id: text})(TicketStore(engine), tmp_path, ScriptedModel(answers))
    return analyser.process(ticket_id, task_id=task_id, retries_left=retries_left)


# --- Una corrida que acaba bien ------------------------------------------------------------------


def test_a_discarded_ticket_keeps_its_markdown_its_attempt_and_its_trace(engine, tmp_path, new_ticket):
    ticket_id = new_ticket()
    assert analyse(engine, tmp_path, ticket_id, DISCARD) == "discarded"
    ticket = read(engine, ticket_id)
    assert (ticket.status, ticket.pipeline_state, ticket.pipeline_attempts, ticket.pipeline_task_id) == ("descartado", None, 1, "task-1")
    assert "training workshop" in (tmp_path / f"{ticket_id}.md").read_text(encoding="utf-8")
    [run] = runs(engine, ticket_id)
    assert (run.outcome, run.attempt) == ("discarded", 1)
    assert [node["name"] for node in run.trace["nodes"]] == ["convert", "classify", "discard"]


def test_the_trace_has_the_nodes_in_order_the_departments_and_the_calls(engine, tmp_path, new_ticket):
    ticket_id = new_ticket()
    analyse(engine, tmp_path, ticket_id, ANSWERS, text=FORMAL_RFP)
    [run] = runs(engine, ticket_id)
    names = [node["name"] for node in run.trace["nodes"]]
    assert names[:5] == ["convert", "classify", "extract_metadata", "readability", "orchestrate"]
    assert sorted(names[5:7]) == ["worker_capacitacion", "worker_seleccion"]
    assert names[7:] == ["synthesize", "persist_and_handoff"]
    assert all(node["ok"] and node["duration_ms"] >= 0 for node in run.trace["nodes"])
    assert (run.trace["departments"], run.trace["llm_calls"], run.trace["errors"]) == (["seleccion", "capacitacion"], 6, {})


def test_the_trace_has_no_content(engine, tmp_path, new_ticket):
    ticket_id = new_ticket()
    analyse(engine, tmp_path, ticket_id, ANSWERS, text=FORMAL_RFP)
    trace = str(runs(engine, ticket_id)[0].trace)
    for content in ("Almendra", "jefes", "90.000", "Zaragoza", "propuesta"):
        assert content not in trace


# --- Fallos -----------------------------------------------------------------------------------------


@pytest.mark.parametrize(("error", "cause", "retry_after"), [
    (provider_error(RateLimitError, 429, {"retry-after": "30"}), "rate_limited", 30),
    (provider_error(RateLimitError, 429), "rate_limited", 60),
    (APITimeoutError(request=REQUEST), "timeout", None),
])
def test_a_transient_failure_waits_for_its_retry(engine, tmp_path, new_ticket, error, cause, retry_after):
    ticket_id = new_ticket()
    with pytest.raises(AnalysisFailedError) as caught:
        analyse(engine, tmp_path, ticket_id, {"classify": failing(error)})
    assert (caught.value.transient, caught.value.retry_after) == (True, retry_after)
    assert "secreto" not in str(caught.value)
    ticket = read(engine, ticket_id)
    assert (ticket.status, ticket.pipeline_state, ticket.last_error_cause, ticket.last_error_class) == (
        "analizando", "queued", cause, type(error).__name__)
    [run] = runs(engine, ticket_id)
    assert run.outcome == "failed" and run.trace["errors"] == {type(error).__name__: 1}
    assert "secreto" not in str(run.trace)


def test_a_retry_that_works_clears_the_error(engine, tmp_path, new_ticket):
    ticket_id = new_ticket()
    with pytest.raises(AnalysisFailedError):
        analyse(engine, tmp_path, ticket_id, {"classify": failing(provider_error(RateLimitError, 429))})
    assert analyse(engine, tmp_path, ticket_id, DISCARD) == "discarded"
    ticket = read(engine, ticket_id)
    assert (ticket.pipeline_attempts, ticket.pipeline_state, ticket.last_error_cause) == (2, None, None)
    assert [run.outcome for run in runs(engine, ticket_id)] == ["failed", "discarded"]


def test_the_last_transient_failure_is_definitive(engine, tmp_path, new_ticket):
    ticket_id = new_ticket()
    with pytest.raises(AnalysisFailedError):
        analyse(engine, tmp_path, ticket_id, {"classify": failing(provider_error(RateLimitError, 429))}, retries_left=False)
    assert read(engine, ticket_id).pipeline_state == "failed"


@pytest.mark.parametrize(("answers", "cause"), [
    ({"classify": "no es JSON"}, "invalid_agent_output"),
    ({"classify": failing(provider_error(AuthenticationError, 401))}, "config"),
])
def test_a_permanent_failure_is_not_retried_and_stays_visible(engine, tmp_path, new_ticket, answers, cause):
    ticket_id = new_ticket()
    with pytest.raises(AnalysisFailedError) as caught:
        analyse(engine, tmp_path, ticket_id, answers)
    assert caught.value.transient is False
    ticket = read(engine, ticket_id)
    assert (ticket.status, ticket.pipeline_state, ticket.last_error_cause) == ("analizando", "failed", cause)


def test_a_broken_pdf_fails_without_calling_the_model(engine, tmp_path, new_ticket):
    ticket_id = new_ticket(b"%PDF-1.4\nroto")
    with pytest.raises(AnalysisFailedError):
        analyse(engine, tmp_path, ticket_id, {})
    assert read(engine, ticket_id).last_error_cause in {"conversion", "empty_document"}
    assert runs(engine, ticket_id)[0].trace["llm_calls"] == 0


def test_the_soft_time_limit_is_recorded_and_reaches_the_queue(engine, tmp_path, new_ticket):
    ticket_id = new_ticket()
    with pytest.raises(SoftTimeLimitExceeded):
        analyse(engine, tmp_path, ticket_id, {"classify": failing(SoftTimeLimitExceeded())})
    ticket = read(engine, ticket_id)
    assert (ticket.pipeline_state, ticket.last_error_cause) == ("failed", "time_limit")


# --- De quién es el ticket --------------------------------------------------------------------------------


def test_a_missing_or_finished_ticket_is_skipped_without_calling_the_model(engine, tmp_path, new_ticket):
    for ticket_id in (uuid4(), new_ticket(status="descartado", pipeline_state=None), new_ticket(status="analisis_completo", pipeline_state=None)):
        assert analyse(engine, tmp_path, ticket_id, {}) == SKIPPED


def test_another_task_does_not_take_a_running_ticket_but_a_redelivery_does(engine, tmp_path, new_ticket):
    ticket_id = new_ticket(pipeline_state="running", pipeline_task_id="task-1", pipeline_run_id=uuid4(), pipeline_started_at=utc_now())
    assert analyse(engine, tmp_path, ticket_id, {}, task_id="task-2") == SKIPPED
    assert read(engine, ticket_id).pipeline_task_id == "task-1"
    assert analyse(engine, tmp_path, ticket_id, DISCARD, task_id="task-1") == "discarded"


def stale(new_ticket, minutes_more: int) -> UUID:
    started = utc_now() - timedelta(seconds=STALE_AFTER_SECONDS) - timedelta(minutes=minutes_more)
    return new_ticket(pipeline_state="running", pipeline_task_id="muerta", pipeline_run_id=uuid4(), pipeline_started_at=started, pipeline_attempts=1)


def test_a_ticket_running_for_too_long_becomes_failed(engine, new_ticket):
    old, recent = stale(new_ticket, 1), stale(new_ticket, -5)
    assert TicketStore(engine).recover_stale() == [old]
    ticket = read(engine, old)
    assert (ticket.status, ticket.pipeline_state, ticket.last_error_cause, ticket.pipeline_run_id) == ("analizando", "failed", "stale", None)
    assert read(engine, recent).pipeline_state == "running"
    assert TicketStore(engine).recover_stale() == []


# --- Reproceso ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("state", ["queued", "failed"])
def test_a_failed_or_lost_ticket_can_be_requeued(engine, new_ticket, state):
    ticket_id = new_ticket(pipeline_state=state, pipeline_attempts=4, last_error_class="RateLimitError", last_error_cause="rate_limited")
    TicketStore(engine).requeue(ticket_id)
    ticket = read(engine, ticket_id)
    assert (ticket.pipeline_state, ticket.pipeline_attempts) == ("queued", 4)


def test_a_finished_running_or_missing_ticket_cannot_be_requeued(engine, new_ticket):
    running = new_ticket(pipeline_state="running", pipeline_task_id="x", pipeline_started_at=utc_now())
    for ticket_id in (uuid4(), new_ticket(status="descartado", pipeline_state=None), running):
        with pytest.raises(NotReprocessableError):
            TicketStore(engine).requeue(ticket_id)


@pytest.fixture
def script():
    spec = importlib.util.spec_from_file_location("rfp_tickets_script", ROOT / "scripts" / "rfp_tickets.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_script_lists_shows_and_reprocesses(engine, tmp_path, new_ticket, script, capsys):
    store, sent = ResponseStore(engine), []
    queue = SimpleNamespace(submit=lambda name, kwargs, owner_id: sent.append((name, kwargs)) or SimpleNamespace(task_id="nueva"))
    ticket_id = new_ticket()
    with pytest.raises(AnalysisFailedError):
        analyse(engine, tmp_path, ticket_id, {"classify": "no es JSON"})
    assert script.list_tickets(store, 5) == 0
    assert script.show_ticket(store, ticket_id) == 0
    printed = capsys.readouterr().out
    assert str(ticket_id) in printed and "invalid_agent_output" in printed and "classify" in printed
    assert script.reprocess(store, queue, ticket_id) == 0
    assert sent == [("task_queue.rfp_intake", {"ticket_id": str(ticket_id)})]
    assert analyse(engine, tmp_path, ticket_id, DISCARD) == "discarded"
    assert script.reprocess(store, queue, ticket_id) == 1
    assert len(sent) == 1
    with Session(engine) as session:
        assert len(session.exec(select(RfpMetadata)).all()) == 1


def test_the_script_without_configuration_says_so(script, monkeypatch, capsys):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert script.main(["list"]) == 2
    assert "DATABASE_URL" in capsys.readouterr().err
