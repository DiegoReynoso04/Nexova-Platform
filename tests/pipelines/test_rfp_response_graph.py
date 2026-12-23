"""El grafo `rfp_response` (Hito 9, Parte 2): ciclo generador-evaluador, límite, paralelismo y handoff a la Parte 3.

Con SQLite en un archivo temporal, sin red, modelo ni Supabase:

    services/api/.venv/Scripts/python -m pytest tests/pipelines/test_rfp_response_graph.py -W error
"""

import json
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from app.modules.rfp.evaluation import EvaluationResult
from app.modules.rfp.models import RfpTicket
from app.modules.rfp.response_handoff import ResponseHandoff
from nexova_shared.rfp import MAX_ITERATIONS
from rfp_response import graph as response_graph
from rfp_response.graph import NODE_NAMES, SECTIONS, GraphStructureError, build_graph, compile_graph, mermaid
from rfp_response.runner import Responder, ResponseFailedError
from rfp_response.section_graph import EVALUATORS, Tools, build_section_graph
from rfp_response.store import ResponseStore
from rfp_response_support import (CAPACITACION, GOOD_BODY, GOOD_QUOTES, SELECCION, SOPORTE, TICKET, add_ticket, covered, draft, file_engine,
                                  good_answers, handoff, read_iterations, read_section, read_ticket)
from rfp_support import ScriptedModel
from sqlmodel import Session

ROOT = Path(__file__).resolve().parents[2]
CONTRACT = ROOT / "docs" / "rfp" / "handoff-p3-schema.json"
NO_SLA = GOOD_BODY[SOPORTE].replace("Trabajamos con un SLA de respuesta de 24 horas.", "Trabajamos con rapidez.")
FAST_CLOSE = GOOD_BODY[SELECCION].replace("nunca será inferior a 15 días hábiles", "será en 10 días hábiles")


@pytest.fixture
def engine(tmp_path):
    engine = file_engine(tmp_path / "rfp.db")
    yield engine
    engine.dispose()


def respond(engine, answers, *, retrieve=lambda _question: [], task_id="task-1", retries_left=True, **options):
    model = answers if isinstance(answers, ScriptedModel) else ScriptedModel(answers)
    outcome = Responder(ResponseStore(engine), model, retrieve, **options).process(TICKET, task_id=task_id, retries_left=retries_left)
    return outcome, model


# --- Estructura ------------------------------------------------------------------------------------------


def unused_tools():
    return Tools(model=ScriptedModel({}), run=SimpleNamespace())


def test_it_compiles_without_configuration_and_every_node_is_reachable():
    compiled = compile_graph(build_graph(unused_tools()))
    assert set(NODE_NAMES) <= set(compiled.get_graph().nodes)
    assert all(name in mermaid(compiled) for name in NODE_NAMES)


@pytest.mark.parametrize("department", [SELECCION, CAPACITACION, SOPORTE])
def test_each_department_has_a_graph_with_its_generator_and_three_parallel_evaluators(department):
    drawn = compile_graph(build_section_graph(department, unused_tools())).get_graph()
    generator = f"generate_{department.value}"
    edges = {(edge.source, edge.target) for edge in drawn.edges}
    assert [name for name in drawn.nodes if name.startswith("generate_")] == [generator]
    for evaluator in EVALUATORS:
        assert (generator, evaluator) in edges and (evaluator, "merge_evaluation") in edges
    assert ("merge_evaluation", generator) in edges and ("merge_evaluation", "__end__") in edges


def test_an_unreachable_node_does_not_compile():
    graph = build_graph(unused_tools())
    graph.add_node("suelto", lambda state: {})
    with pytest.raises(GraphStructureError):
        compile_graph(graph)


# --- Una sección que pasa a la primera -----------------------------------------------------------------------


def test_a_response_that_passes_leaves_the_ticket_ready_for_part_3(engine):
    add_ticket(engine, handoff(SOPORTE))
    outcome, model = respond(engine, good_answers(SOPORTE))
    ticket, section = read_ticket(engine), read_section(engine, SOPORTE)
    assert outcome == "completed"
    assert (ticket.status, ticket.response_status, ticket.handoff_status) == ("analisis_completo", "en_evaluacion", "consumed")
    assert (ticket.handoff_p3_status, ticket.pipeline_state, ticket.pipeline_attempts) == ("ready", None, 1)
    assert (section.section_status, section.iteration) == ("passed", 1)
    assert section.draft_content.startswith(GOOD_BODY[SOPORTE])
    assert "Pendiente de confirmar:\n- ¿Qué canales hay que atender?" in section.draft_content
    assert section.evaluation_results["overall_pass"] is True
    # Las columnas de la Parte 3 siguen sin usarse.
    assert (section.approval_status, section.approver, section.approved_at) == (None, None, None)
    assert [request.agent for request in model.requests] == ["generate_soporte", "relevance_soporte"]


def test_only_the_active_departments_are_generated(engine):
    add_ticket(engine, handoff(CAPACITACION))
    _, model = respond(engine, good_answers(CAPACITACION))
    assert {request.agent for request in model.requests} == {"generate_capacitacion", "relevance_capacitacion"}


# --- El ciclo ------------------------------------------------------------------------------------------------------


def test_a_compliance_failure_goes_back_with_its_feedback_and_passes_the_second_time(engine):
    add_ticket(engine, handoff(SELECCION))
    answers = good_answers(SELECCION) | {"generate_seleccion": [draft(SELECCION, FAST_CLOSE), draft(SELECCION)]}
    _, model = respond(engine, answers)
    first, second = read_iterations(engine, SELECCION)
    assert first.evaluation_results["compliance"]["rule_ids"] == ["executive-search-min-15-days", "no-invented-figures"]
    assert (first.overall_pass, second.overall_pass) == (False, True)
    assert "10 días hábiles" in first.draft_content and "10 días hábiles" not in second.draft_content
    prompts = [request.user for request in model.requests if request.agent == "generate_seleccion"]
    assert "No comprometas un cierre de menos de 15 días hábiles" not in prompts[0]
    assert "No comprometas un cierre de menos de 15 días hábiles" in prompts[1]
    assert (first.llm_calls, second.llm_calls) == (2, 2)
    section = read_section(engine, SELECCION)
    assert (section.section_status, section.iteration) == ("passed", 2)


def test_a_missing_aspect_goes_back_naming_it(engine):
    """El fallo genérico: la pertinencia, no una regla del BRIEFING."""
    add_ticket(engine, handoff(SOPORTE))
    answers = good_answers(SOPORTE) | {"relevance_soporte": [covered("un equipo de 9 agentes", ""), GOOD_QUOTES[SOPORTE]]}
    _, model = respond(engine, answers)
    first, second = read_iterations(engine, SOPORTE)
    assert first.evaluation_results["relevance"] == {"pass": False, "missing_aspects": ["Turnos: Tardes y fines de semana"]}
    assert first.evaluation_results["compliance"]["pass"] is True
    assert second.overall_pass is True
    assert "No cubre «Turnos: Tardes y fines de semana»" in [r.user for r in model.requests if r.agent == "generate_soporte"][1]


def test_the_limit_ends_in_human_review_with_the_last_draft_and_its_evaluation(engine):
    add_ticket(engine, handoff(SOPORTE))
    drafts = [draft(SOPORTE, NO_SLA.replace("Cada mes", start)) for start in ("Cada mes", "Al mes", "Mes a mes")]
    _, model = respond(engine, good_answers(SOPORTE) | {"generate_soporte": drafts})
    assert model.count("generate_soporte") == MAX_ITERATIONS == 3
    ticket, section, history = read_ticket(engine), read_section(engine, SOPORTE), read_iterations(engine, SOPORTE)
    assert (ticket.response_status, ticket.handoff_p3_status, ticket.pipeline_state) == ("needs_human_review", "ready", None)
    assert (section.section_status, section.iteration, len(history)) == ("needs_human_review", 3, 3)
    assert "Mes a mes" in section.draft_content
    assert section.evaluation_results["compliance"]["rule_ids"] == ["support-sla-24h"]
    [delivered] = ResponseHandoff.model_validate(ticket.handoff_p3_payload).departments
    assert (delivered.section_status, delivered.iterations) == ("needs_human_review", 3)
    assert delivered.draft_content == section.draft_content
    assert delivered.evaluation == EvaluationResult.model_validate(section.evaluation_results)


def test_the_limit_can_only_be_lowered_for_one_run(engine):
    add_ticket(engine, handoff(SOPORTE))
    respond(engine, good_answers(SOPORTE) | {"generate_soporte": draft(SOPORTE, NO_SLA)}, max_iterations=1)
    assert read_ticket(engine).response_status == "needs_human_review"
    assert len(read_iterations(engine, SOPORTE)) == 1


# --- Paralelismo ------------------------------------------------------------------------------------------------------


def test_one_department_fails_and_the_other_passes_without_waiting(engine):
    add_ticket(engine, handoff(SELECCION, SOPORTE))
    respond(engine, good_answers(SELECCION, SOPORTE) | {"generate_seleccion": draft(SELECCION, FAST_CLOSE)})
    assert (read_section(engine, SELECCION).section_status, read_section(engine, SOPORTE).section_status) == ("needs_human_review", "passed")
    assert (len(read_iterations(engine, SELECCION)), len(read_iterations(engine, SOPORTE))) == (3, 1)
    payload = ResponseHandoff.model_validate(read_ticket(engine).handoff_p3_payload)
    assert payload.needs_human_review is True
    assert [(item.department_id, item.section_status) for item in payload.departments] == [
        ("seleccion", "needs_human_review"), ("soporte", "passed")]


def test_the_departments_run_at_the_same_time(engine):
    """Con una barrera: si uno esperara al otro, ninguno pasaría."""
    add_ticket(engine, handoff(SELECCION, SOPORTE))
    barrier = threading.Barrier(2, timeout=10)
    answers = good_answers(SELECCION, SOPORTE)
    for item in (SELECCION, SOPORTE):
        answers[f"generate_{item.value}"] = lambda _request, item=item: (barrier.wait(), draft(item))[1]
    respond(engine, answers)
    assert read_ticket(engine).handoff_p3_payload["needs_human_review"] is False


def test_the_three_evaluators_run_at_the_same_time_and_none_overwrites_another(engine, monkeypatch):
    add_ticket(engine, handoff(SOPORTE))
    barrier = threading.Barrier(3, timeout=10)
    module = __import__("rfp_response.section_graph", fromlist=["x"])
    for name in ("evaluate_readability", "evaluate_relevance", "evaluate_compliance"):
        original = getattr(module, name)
        monkeypatch.setattr(module, name, lambda *args, original=original: (barrier.wait(), original(*args))[1])
    respond(engine, good_answers(SOPORTE))
    evaluation = read_section(engine, SOPORTE).evaluation_results
    assert all(evaluation[key]["pass"] is True for key in EVALUATORS)


def test_a_technical_failure_of_one_department_lets_the_other_finish_and_is_resumed(engine):
    add_ticket(engine, handoff(SELECCION, SOPORTE))
    broken = good_answers(SELECCION, SOPORTE) | {
        "generate_seleccion": [draft(SELECCION, FAST_CLOSE), TimeoutError("lento")]}
    with pytest.raises(ResponseFailedError):
        respond(engine, broken)
    ticket = read_ticket(engine)
    assert (ticket.response_status, ticket.handoff_p3_status) == ("en_evaluacion", None)
    assert ticket.pipeline_state in {"queued", "failed"}
    assert read_section(engine, SOPORTE).section_status == "passed"
    assert len(read_iterations(engine, SELECCION)) == 1

    outcome, model = respond(engine, good_answers(SELECCION, SOPORTE), task_id="task-2")
    assert outcome == "completed"
    # Solo la sección que faltaba, y desde donde se quedó: iteración 2, con su feedback.
    assert {request.agent for request in model.requests} == {"generate_seleccion", "relevance_seleccion"}
    assert "No comprometas un cierre de menos de 15 días hábiles" in model.prompt("generate_seleccion")
    assert [item.iteration for item in read_iterations(engine, SELECCION)] == [1, 2]
    assert read_ticket(engine).handoff_p3_status == "ready"


# --- Base de conocimiento -------------------------------------------------------------------------------------------------


def test_the_knowledge_base_is_a_help_and_its_citations_travel_with_the_draft(engine):
    add_ticket(engine, handoff(CAPACITACION))
    chunk = {"citation": "nexova-service-lines.es.md › Líneas", "text": "Programas de 4, 8 o 12 semanas."}
    answers = good_answers(CAPACITACION) | {"generate_capacitacion": draft(CAPACITACION, used_sources=["P1"])}
    _, model = respond(engine, answers, retrieve=lambda _question: [chunk])
    assert "[P1] Programas de 4, 8 o 12 semanas." in model.prompt("generate_capacitacion")
    assert read_iterations(engine, CAPACITACION)[0].sources == [chunk["citation"]]
    assert read_ticket(engine).handoff_p3_payload["departments"][0]["sources"] == [chunk["citation"]]


def test_without_the_knowledge_base_the_draft_is_written_anyway(engine):
    def down(_question):
        raise ConnectionError("qdrant")
    add_ticket(engine, handoff(CAPACITACION))
    assert respond(engine, good_answers(CAPACITACION), retrieve=down)[0] == "completed"
    run = ResponseStore(engine).runs(TICKET)[0]
    [node] = [node for node in run.trace["nodes"] if node["name"] == "retrieve_policies"]
    assert (node["ok"], node["excerpts"], node["skipped_because"]) == (True, 0, "ConnectionError")


# --- Entrada y salida ---------------------------------------------------------------------------------------------------------


def test_an_invalid_handoff_fails_without_calling_the_model(engine):
    add_ticket(engine, handoff(SOPORTE))
    with Session(engine) as session:
        ticket = session.get(RfpTicket, TICKET)
        ticket.handoff_payload = handoff(SOPORTE).model_dump(mode="json") | {"contract_version": "9.9"}
        session.add(ticket)
        session.commit()
    with pytest.raises(ResponseFailedError) as caught:
        respond(engine, {})
    assert (caught.value.error_class, caught.value.transient) == ("InvalidHandoffError", False)
    ticket = read_ticket(engine)
    assert (ticket.response_status, ticket.pipeline_state, ticket.last_error_cause) == ("generando_borrador", "failed", "internal")


def test_the_handoff_to_part_3_follows_its_published_schema(engine):
    add_ticket(engine, handoff(SELECCION, CAPACITACION))
    respond(engine, good_answers(SELECCION, CAPACITACION))
    payload = read_ticket(engine).handoff_p3_payload
    assert ResponseHandoff.model_validate(payload).document() == payload
    assert (payload["contract_version"], payload["ticket_id"], payload["currency"]) == ("1.0", str(TICKET), "EUR")
    assert [item["owner"] for item in payload["departments"]] == ["Javier Almeida", "Elena Vargas"]
    assert "pass" in payload["departments"][0]["evaluation"]["readability"]
    assert json.loads(CONTRACT.read_text(encoding="utf-8")) == ResponseHandoff.model_json_schema(by_alias=True)


def test_the_graph_never_reads_the_document():
    for path in (ROOT / "data" / "pipelines" / "rfp_response").rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        for forbidden in ("raw_pdf_path", "convert_pdf", "read_document", "markitdown", ".md\"", "source_excerpts"):
            assert forbidden not in source, (path.name, forbidden)
    assert set(SECTIONS.values()) == {"section_seleccion", "section_capacitacion", "section_soporte"}
    assert response_graph.STEPS_PER_ITERATION == 3
