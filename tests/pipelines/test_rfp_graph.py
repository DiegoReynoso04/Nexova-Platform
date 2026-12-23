"""Pipeline de RFPs (Hito 9): orquestador, workers, conflictos, sintetizador, grafo, persistencia y handoff.

Con el venv de `services/api`, sin red, sin modelo y sin Supabase (SQLite en memoria):

    services/api/.venv/Scripts/python -m pytest tests/pipelines/test_rfp_graph.py -W error
"""

import json
import threading
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from app.modules.inventory.database import build_engine
from app.modules.rfp.handoff import HandoffPayload
from app.modules.rfp.models import RFP_TABLES, RfpDepartmentSection, RfpMetadata, RfpTicket
from langgraph.graph import END, START, StateGraph
from nexova_shared.rfp import DEPARTMENTS, DepartmentId
from rfp_intake import graph as rfp_graph
from rfp_intake.conflicts import find_conflicts, mentioned_currencies
from rfp_intake.documents import MAX_ANALYSED_CHARS, split_fragments
from rfp_intake.errors import InvalidAgentOutputError
from rfp_intake.metadata import Metadata
from rfp_intake.orchestrate import NO_DEPARTMENT_QUESTION, UNKNOWN_DEPARTMENT_REASON, orchestrate
from rfp_intake.readability_metrics import DISCARDED
from rfp_intake.state import RfpState
from rfp_intake.store import LostTicketError, TicketStore
from rfp_intake.synthesize import synthesize
from rfp_intake.workers import DepartmentFindings, Fact, Finding, SharedMetadata, WorkOrder, run_worker
from rfp_support import FORMAL_RFP, INFORMAL_RFP, SUPPLIER_PITCH, ScriptedModel
from sqlmodel import Session, select

ROOT = Path(__file__).resolve().parents[2]
FORMAL_FRAGMENTS = split_fragments(FORMAL_RFP)
INTRO, HIRING, TRAINING, CLOSING = [fragment.id for fragment in FORMAL_FRAGMENTS]
SHARED = SharedMetadata(client_name="Almendra Logística S.L.", client_hq="España", currency="EUR", deadline=None, budget_range=None)


def order(department: DepartmentId, *texts: str) -> WorkOrder:
    return WorkOrder(department, ["servicio pedido"], SHARED, split_fragments("\n\n".join(f"- {text}" for text in texts)))


def work(department: DepartmentId, output: dict, *texts: str) -> DepartmentFindings:
    return run_worker(ScriptedModel({f"worker_{department.value}": output}), order(department, *texts))


def values(findings: DepartmentFindings, aspect: str) -> list[str]:
    return [item.value for item in findings.key_aspects if item.aspect == aspect]


# --- Orquestador --------------------------------------------------------------------------------


def plan(output: dict, text: str = FORMAL_RFP):
    model = ScriptedModel({"orchestrate": output})
    return orchestrate(model, split_fragments(text), Metadata(services_requested=["Selección"])), model


def test_only_the_requested_departments_are_activated():
    result, _ = plan({"departments": [
        {"department_id": "capacitacion", "services": ["Taller de prevención"], "fragment_ids": [TRAINING]},
        {"department_id": "seleccion", "services": ["Selección de jefes de almacén"], "fragment_ids": [HIRING, CLOSING]},
    ]})
    assert [item.department_id for item in result.assignments] == ["seleccion", "capacitacion"]  # orden del BRIEFING
    assert result.assignments[0].fragment_ids == [HIRING, CLOSING]
    assert result.unmapped_requests == [] and result.open_questions == []


def test_a_department_without_a_service_or_without_a_fragment_is_not_activated():
    """«Por si acaso» no es un motivo: hay que señalar dónde lo pide el documento."""
    result, _ = plan({"departments": [
        {"department_id": "seleccion", "services": ["Selección"], "fragment_ids": [HIRING]},
        {"department_id": "soporte", "services": ["Atención al cliente"], "fragment_ids": []},
        {"department_id": "soporte", "services": ["Atención al cliente"], "fragment_ids": ["F99"]},
        {"department_id": "capacitacion", "services": [], "fragment_ids": [TRAINING]},
    ]})
    assert [item.department_id for item in result.assignments] == ["seleccion"]


def test_an_unknown_service_goes_to_unmapped_requests_never_to_a_new_department():
    result, _ = plan({
        "departments": [{"department_id": "legal", "services": ["Asesoría laboral"], "fragment_ids": [INTRO]}],
        "unmapped_requests": [{"request": "Alquiler de carretillas", "reason": "", "fragment_ids": [INTRO]},
                              {"request": "Algo que no está", "reason": "x", "fragment_ids": []},
                              {"request": "Asesoría laboral", "reason": "repetido", "fragment_ids": [INTRO]}],
    })
    assert result.assignments == []
    assert [(item.request, item.reason) for item in result.unmapped_requests] == [
        ("Asesoría laboral", UNKNOWN_DEPARTMENT_REASON), ("Alquiler de carretillas", UNKNOWN_DEPARTMENT_REASON)]
    assert result.open_questions == [NO_DEPARTMENT_QUESTION]


def test_the_orchestrator_prompt_has_the_three_departments_and_no_owner():
    _, model = plan({"departments": []})
    system = model.requests[0].system
    for department in DEPARTMENTS.values():
        assert department.id.value in system and department.name in system
        assert department.owner not in system
    # «¿cuánto costaría?» salía como un servicio que nadie cubre (E2E con nexova-request-2).
    assert "el precio forma parte de la propuesta" in system


# --- Workers ---------------------------------------------------------------------------------------


def test_selection_worker_keeps_what_the_rfp_says():
    findings = work(DepartmentId.SELECCION, {
        "key_aspects": [{"aspect": "roles", "value": "7 jefes de almacén y dos responsables de flota", "source_ids": ["F1"]},
                        {"aspect": "tiempo_de_cierre", "value": "Candidatos en 4 semanas", "source_ids": ["F2"]}],
        "open_questions": [{"aspect": "horas_de_consultoria", "question": "¿Qué dedicación espera del consultor?"}],
    }, "Selección de 7 jefes de almacén y 2 responsables de flota", "Candidatos en 4 semanas")
    assert values(findings, "roles") == ["7 jefes de almacén y dos responsables de flota"]
    assert values(findings, "tiempo_de_cierre") == ["Candidatos en 4 semanas"]
    assert findings.key_aspects[1].source_ids == ["F2"]
    assert findings.open_questions == ["¿Qué dedicación espera del consultor?"]


def test_selection_worker_never_keeps_an_invented_figure():
    findings = work(DepartmentId.SELECCION, {
        "key_aspects": [{"aspect": "roles", "value": "12 jefes de almacén", "source_ids": ["F1"]},
                        {"aspect": "horas_de_consultoria", "value": "Unas 120 horas", "source_ids": ["F1"]}],
        "open_questions": [{"aspect": "horas_de_consultoria", "question": "¿Bastan 120 horas?"}],
    }, "Selección de 7 jefes de almacén")
    assert findings.key_aspects == []
    text = " ".join(findings.open_questions)
    assert "12" not in text and "120" not in text
    assert any(question.startswith("Roles a cubrir: el análisis propuso un dato") for question in findings.open_questions)
    assert DEPARTMENTS[DepartmentId.SELECCION].aspect("tiempo_de_cierre").missing_question in findings.open_questions


def test_support_worker_asks_for_the_volume_when_the_rfp_does_not_say_it():
    agents = DEPARTMENTS[DepartmentId.SOPORTE].aspect("agentes")
    without = work(DepartmentId.SOPORTE, {"key_aspects": [], "open_questions": []}, "Queremos externalizar el soporte")
    assert without.key_aspects == []
    assert without.open_questions == [aspect.missing_question for aspect in DEPARTMENTS[DepartmentId.SOPORTE].aspects]
    vague = work(DepartmentId.SOPORTE, {"key_aspects": [{"aspect": "agentes", "value": "Un equipo de agentes", "source_ids": ["F1"]}]},
                 "Queremos un equipo de agentes")
    assert values(vague, "agentes") == ["Un equipo de agentes"]
    assert agents.missing_question in vague.open_questions


def test_support_worker_validates_figures_against_its_own_excerpts():
    output = {"key_aspects": [{"aspect": "agentes", "value": "9 agentes", "source_ids": ["F1"]},
                              {"aspect": "turnos", "value": "24 horas, 7 días", "source_ids": ["F2"]},
                              {"aspect": "sla", "value": "Respuesta en 2 horas", "source_ids": ["F1"]}]}
    findings = work(DepartmentId.SOPORTE, output, "We probably want nine agents", "Coverage 24/7")
    assert (values(findings, "agentes"), values(findings, "turnos"), values(findings, "sla")) == (["9 agentes"], ["24 horas, 7 días"], [])
    assert DEPARTMENTS[DepartmentId.SOPORTE].aspect("sla").missing_question in findings.open_questions


def test_a_wrong_citation_is_fixed_only_if_another_excerpt_has_the_figures():
    output = {"key_aspects": [{"aspect": "agentes", "value": "9 agentes", "source_ids": ["F2"]},
                              {"aspect": "turnos", "value": "Cobertura nocturna", "source_ids": ["F7"]}]}
    findings = work(DepartmentId.SOPORTE, output, "nine agents", "evenings")
    assert [(item.aspect, item.source_ids) for item in findings.key_aspects] == [("agentes", ["F1"])]


def test_each_worker_has_its_own_prompt_and_only_its_excerpts():
    model = ScriptedModel({f"worker_{department.value}": {"key_aspects": []} for department in DepartmentId})
    for department in DepartmentId:
        run_worker(model, order(department, f"solo para {department.value}"))
    assert len({request.system for request in model.requests}) == 3
    for request in model.requests:
        own = request.agent.removeprefix("worker_")
        assert f"solo para {own}" in request.user
        assert all(f"solo para {other.value}" not in request.user for other in DepartmentId if other.value != own)


# --- Conflictos ---------------------------------------------------------------------------------------


def said(department: DepartmentId, *facts: tuple[str, str]) -> DepartmentFindings:
    return DepartmentFindings(department_id=department, key_aspects=[], open_questions=[], facts=[Fact(fact=name, quote=quote) for name, quote in facts])


def test_a_contradiction_between_workers_is_listed_and_not_resolved():
    [conflict] = find_conflicts(Metadata(), [said(DepartmentId.SELECCION, ("fecha_de_inicio", "a partir del 1 de marzo")),
                                             said(DepartmentId.SOPORTE, ("fecha_de_inicio", "starting March 15"))])
    assert conflict.topic == "Fecha de inicio"
    assert [(side.source, side.value) for side in conflict.values] == [
        ("Talent Selection Operations", "a partir del 1 de marzo"), ("Customer Support (outsourcing)", "starting March 15")]


@pytest.mark.parametrize(("first", "second"), [
    ("18 ago 2026", "August 18, 2026"), ("by August 23rd", "within 3 weeks, by August 23rd"), ("within 3 weeks", "by August 23rd"),
    ("cuanto antes", "el 1 de marzo"),
])
def test_the_same_fact_in_other_words_is_not_a_conflict(first, second):
    assert find_conflicts(Metadata(deadline=first), [said(DepartmentId.SOPORTE, ("plazo_de_la_propuesta", second))]) == []


def test_a_budget_in_another_currency_than_the_headquarters_is_a_conflict():
    [conflict] = find_conflicts(Metadata(client_hq="Miami", currency="USD", budget_range="90.000 EUR"), [])
    assert conflict.topic == "Moneda"
    assert [side.value for side in conflict.values] == ["Miami: USD", "90.000 EUR"]
    assert find_conflicts(Metadata(client_hq="España", currency="EUR", budget_range="90.000 €"), []) == []
    assert mentioned_currencies("unos $50k o 40.000 euros") == {"EUR", "USD"}


# --- Sintetizador ------------------------------------------------------------------------------------------

FINDINGS = [DepartmentFindings(department_id=DepartmentId.SELECCION, open_questions=["¿Qué plazo?"], facts=[],
                               key_aspects=[Finding(aspect="roles", label="Roles a cubrir", value="7 jefes", source_ids=["F1"])])]


def test_synthesizer_owners_come_from_the_briefing_and_conflicts_travel_untouched():
    conflicts = find_conflicts(Metadata(client_hq="Miami", currency="USD", budget_range="90.000 EUR"), [])
    model = ScriptedModel({"synthesize": {"overview": "Piden 7 jefes.", "workstreams": [
        {"department_id": "seleccion", "request": "Plan para los 7 jefes.", "asks": ["Confirmar perfiles", "Reservar 300 horas"]},
        {"department_id": "legal", "request": "Nada", "asks": []}]}})
    result = synthesize(model, Metadata(), FINDINGS, [], conflicts, ["¿Presupuesto?"])
    [stream] = result.workstreams
    assert (stream.department.owner, stream.request, stream.asks) == ("Javier Almeida", "Plan para los 7 jefes.", ["Confirmar perfiles"])
    prompt = model.prompt("synthesize")
    assert "90.000 EUR" in prompt and "¿Presupuesto?" in prompt
    assert all(department.owner not in prompt for department in DEPARTMENTS.values())


def test_synthesizer_text_with_an_invented_figure_or_a_missing_department_is_replaced():
    model = ScriptedModel({"synthesize": {"overview": "Costará 50.000 euros.", "workstreams": []}})
    result = synthesize(model, Metadata(client_name="Acme", services_requested=["Selección."]), FINDINGS, [], [], [])
    assert result.overview == "Acme pide: Selección. Departamentos implicados: Talent Selection Operations."
    assert result.workstreams[0].request.startswith("Preparar su parte de la propuesta: roles a cubrir")


# --- Grafo completo, persistencia y handoff ---------------------------------------------------------------------

ANSWERS = {
    "classify": {"is_rfp": True, "confidence": 0.98, "reason": "Solicita una propuesta para dos servicios."},
    "extract_metadata": {
        "client_name": "Almendra Logística S.L.", "rfp_reference": "ALM-77/B", "client_hq": "España",
        "client_hq_evidence": "con sede en Zaragoza", "deadline": "hasta el 14 de octubre de 2031",
        "budget_range": "Presupuesto máximo: 90.000 EUR", "services_requested": ["Selección", "Formación"], "scope": ["64 operarios"]},
    "orchestrate": {"departments": [
        {"department_id": "seleccion", "services": ["Selección"], "fragment_ids": [HIRING]},
        {"department_id": "capacitacion", "services": ["Formación"], "fragment_ids": [TRAINING]}]},
    "worker_seleccion": {"key_aspects": [{"aspect": "roles", "value": "7 jefes de almacén y 2 responsables de flota", "source_ids": [HIRING]}]},
    "worker_capacitacion": {"key_aspects": [
        {"aspect": "programas", "value": "Taller de prevención de riesgos", "source_ids": [TRAINING]},
        {"aspect": "participantes", "value": "64 operarios", "source_ids": [TRAINING]},
        {"aspect": "modalidad", "value": "Presencial", "source_ids": [TRAINING]}]},
    "synthesize": {"overview": "Almendra pide selección y formación.", "workstreams": [
        {"department_id": "seleccion", "request": "Plan de búsqueda.", "asks": ["Confirmar perfiles"]},
        {"department_id": "capacitacion", "request": "Diseño del taller.", "asks": ["Confirmar fechas"]}]},
}


@pytest.fixture
def engine():
    engine = build_engine("sqlite://")
    for table in RFP_TABLES:
        table.create(engine)
    yield engine
    engine.dispose()


def new_ticket(engine, run_id: UUID) -> UUID:
    ticket_id = uuid4()
    with Session(engine) as session:
        session.add(RfpTicket(ticket_id=ticket_id, original_filename="rfp.pdf", raw_pdf_path="x", pipeline_state="running", pipeline_run_id=run_id))
        session.commit()
    return ticket_id


def run(engine, text: str, answers: dict):
    run_id = uuid4()
    ticket_id = new_ticket(engine, run_id)
    store = TicketStore(engine)
    model = ScriptedModel(answers)
    tools = rfp_graph.Tools(read_document=lambda _id: text, model=model,
                            persist=lambda identifier, record: store.finish(UUID(identifier), run_id, record))
    final = rfp_graph.compile_graph(rfp_graph.build_graph(tools)).invoke({"ticket_id": str(ticket_id)})
    with Session(engine) as session:
        ticket = session.get(RfpTicket, ticket_id)
        metadata = session.get(RfpMetadata, ticket_id)
        sections = session.exec(select(RfpDepartmentSection).where(RfpDepartmentSection.ticket_id == ticket_id)).all()
        session.expunge_all()
    return final, model, ticket, metadata, {section.department_id: section for section in sections}


def test_a_complete_analysis_is_saved_with_its_handoff(engine):
    final, model, ticket, metadata, sections = run(engine, FORMAL_RFP, ANSWERS)
    assert final["outcome"] == "completed"
    assert (ticket.status, ticket.pipeline_state, ticket.rfp_id, ticket.handoff_status) == ("analisis_completo", "queued", "ALM-77/B", "pending")
    assert (metadata.client_hq, metadata.currency, metadata.departments_needed) == ("España", "EUR", ["seleccion", "capacitacion"])
    assert set(sections) == {"seleccion", "capacitacion"}
    assert model.count("worker_soporte") == 0
    for section in sections.values():
        assert (section.draft_content, section.evaluation_results, section.approval_status, section.approver, section.approved_at) == (None,) * 5
    assert sections["capacitacion"].source_excerpts[0]["id"] == TRAINING
    payload = HandoffPayload.model_validate(ticket.handoff_payload)
    assert payload.contract_version == "1.0" and payload.ticket_id == ticket.ticket_id
    assert [(item.department_id, item.owner) for item in payload.departments] == [("seleccion", "Javier Almeida"), ("capacitacion", "Elena Vargas")]
    assert [item.request for item in payload.workstreams] == ["Plan de búsqueda.", "Diseño del taller."]
    assert payload.departments[1].key_aspects == [type(payload.departments[1].key_aspects[0])(**item) for item in sections["capacitacion"].key_aspects]
    excerpt = payload.departments[1].source_excerpts[0]
    assert FORMAL_RFP[excerpt.start:excerpt.end].startswith("- Taller de prevención")


def test_a_worker_only_sees_its_own_part_of_the_document(engine):
    _, model, *_ = run(engine, FORMAL_RFP, ANSWERS)
    assert "jefes de almacén" in model.prompt("worker_seleccion") and "prevención" not in model.prompt("worker_seleccion")
    assert "prevención" in model.prompt("worker_capacitacion") and "jefes de almacén" not in model.prompt("worker_capacitacion")
    assert "ALM-77/B" not in model.prompt("worker_seleccion")


def test_the_workers_run_in_parallel(engine):
    """Cada worker espera al otro: en serie, la barrera vencería."""
    barrier = threading.Barrier(2, timeout=5)

    def meet(output):
        def answer(_request):
            barrier.wait()
            return output
        return answer

    answers = ANSWERS | {name: meet(ANSWERS[name]) for name in ("worker_seleccion", "worker_capacitacion")}
    assert run(engine, FORMAL_RFP, answers)[0]["outcome"] == "completed"


def test_a_discarded_document_stops_after_the_classifier(engine):
    answers = {"classify": {"is_rfp": False, "confidence": 0.95, "reason": "Un proveedor ofrece material de oficina."}}
    final, model, ticket, metadata, sections = run(engine, SUPPLIER_PITCH, answers)
    assert final["outcome"] == "discarded"
    assert (ticket.status, ticket.handoff_status, ticket.handoff_payload, sections) == ("descartado", None, None, {})
    assert (metadata.is_rfp, metadata.classification_reason) == (False, "Un proveedor ofrece material de oficina.")
    assert (metadata.client_name, metadata.readability_note) == (None, DISCARDED)
    assert metadata.markdown_chars == len(SUPPLIER_PITCH)
    assert [request.agent for request in model.requests] == ["classify"]


def test_an_rfp_that_no_department_covers_is_complete_without_workers(engine):
    answers = ANSWERS | {"orchestrate": {"departments": [], "unmapped_requests": [
        {"request": "Alquiler de carretillas", "reason": "Nexova no alquila maquinaria.", "fragment_ids": [INTRO]}]},
        "synthesize": {"overview": "Nadie lo cubre.", "workstreams": []}}
    _, model, ticket, _, sections = run(engine, FORMAL_RFP, answers)
    assert ticket.status == "analisis_completo" and sections == {}
    assert ticket.handoff_payload["unmapped_requests"] == [{"request": "Alquiler de carretillas", "reason": "Nexova no alquila maquinaria."}]
    assert NO_DEPARTMENT_QUESTION in ticket.handoff_payload["open_questions"]
    assert not any(request.agent.startswith("worker_") for request in model.requests)


def test_a_failure_halfway_saves_nothing(engine):
    with pytest.raises(InvalidAgentOutputError):
        run(engine, FORMAL_RFP, ANSWERS | {"worker_capacitacion": "no es JSON"})
    with Session(engine) as session:
        [ticket] = session.exec(select(RfpTicket)).all()
        assert (ticket.status, ticket.pipeline_state) == ("analizando", "running")
        assert session.exec(select(RfpMetadata)).all() == [] and session.exec(select(RfpDepartmentSection)).all() == []


def test_a_run_that_lost_its_ticket_writes_nothing(engine):
    ticket_id = new_ticket(engine, uuid4())
    tools = rfp_graph.Tools(lambda _id: FORMAL_RFP, ScriptedModel(ANSWERS),
                            lambda identifier, record: TicketStore(engine).finish(UUID(identifier), uuid4(), record))
    with pytest.raises(LostTicketError):
        rfp_graph.compile_graph(rfp_graph.build_graph(tools)).invoke({"ticket_id": str(ticket_id)})
    with Session(engine) as session:
        assert session.get(RfpTicket, ticket_id).status == "analizando"


def test_a_document_longer_than_the_limit_is_reported_not_silently_cut(engine):
    _, model, ticket, metadata, _ = run(engine, FORMAL_RFP + "\n\nanexo " * MAX_ANALYSED_CHARS, ANSWERS)
    assert rfp_graph.TRUNCATED_QUESTION in ticket.handoff_payload["open_questions"]
    assert metadata.markdown_chars > MAX_ANALYSED_CHARS
    assert len(model.prompt("classify")) < MAX_ANALYSED_CHARS + 500


def test_the_graph_compiles_without_configuration_and_draws_every_node():
    compiled = rfp_graph.compile_graph(rfp_graph.build_graph(rfp_graph.Tools(None, None, None)))
    drawn = rfp_graph.mermaid(compiled)
    for name in rfp_graph.NODE_NAMES:
        assert f"{name}({name})" in drawn
    for document in ("design.md", "design.es.md"):  # el diagrama publicado es el del grafo real
        published = (ROOT / "docs" / "rfp" / document).read_text(encoding="utf-8")
        assert drawn.partition("---\ngraph TD;")[2].strip() in published, document


def test_an_unreachable_node_does_not_compile():
    graph = StateGraph(RfpState)
    graph.add_node("convert", lambda state: {})
    graph.add_node("orphan", lambda state: {})
    graph.add_edge(START, "convert")
    graph.add_edge("convert", END)
    with pytest.raises(rfp_graph.GraphStructureError, match="orphan"):
        rfp_graph.compile_graph(graph)


def test_the_published_schema_is_the_one_of_the_model():
    """docs/rfp/handoff-schema.json se genera del modelo: si cambia el contrato, hay que regenerarlo."""
    published = json.loads((ROOT / "docs" / "rfp" / "handoff-schema.json").read_text(encoding="utf-8"))
    assert published == HandoffPayload.model_json_schema()


def test_the_informal_rfp_keeps_the_figure_written_as_a_word(engine):
    fragments = split_fragments(INFORMAL_RFP)
    answers = {
        "classify": ANSWERS["classify"],
        "extract_metadata": {"client_name": "Harbor Pills Inc", "client_hq": "Miami", "client_hq_evidence": "out of Tampa, Florida",
                             "services_requested": ["Atención al cliente"], "scope": ["9 agentes"]},
        "orchestrate": {"departments": [{"department_id": "soporte", "services": ["Atención al cliente"], "fragment_ids": [fragments[0].id]}]},
        "worker_soporte": {"key_aspects": [{"aspect": "agentes", "value": "9 agentes", "source_ids": [fragments[0].id]},
                                           {"aspect": "turnos", "value": "Tardes y fines de semana", "source_ids": [fragments[0].id]}]},
        "synthesize": {"overview": "Piden 9 agentes.", "workstreams": [{"department_id": "soporte", "request": "Dotación de 9 agentes.", "asks": []}]},
    }
    _, _, ticket, metadata, sections = run(engine, INFORMAL_RFP, answers)
    assert (metadata.currency, set(sections)) == ("USD", {"soporte"})
    assert sections["soporte"].key_aspects[0]["value"] == "9 agentes"
    assert sections["soporte"].open_questions == [DEPARTMENTS[DepartmentId.SOPORTE].aspect("sla").missing_question]
    assert ticket.handoff_payload["overview"] == "Piden 9 agentes."
