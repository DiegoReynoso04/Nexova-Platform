"""El grafo `rfp_intake`: nodos, aristas condicionales y compilación explícita.

    START → convert → classify ─┬─(no es una RFP)─→ discard → END
                                └─(sí)─→ extract_metadata → readability → orchestrate
        ┌───────────────────────────────────────────────────────────────────────┘
        ├─(Send, uno por departamento activo, en paralelo)─→ worker_* ─┐
        └─(ningún departamento)────────────────────────────→ synthesize → persist_and_handoff → END

`build_graph(tools)` devuelve el `StateGraph` sin compilar; `compile_graph()` lo valida y lo compila.
Compilar no necesita ni la configuración del modelo ni la base: todo lo de fuera entra por `Tools`,
y los tests pasan dobles. Sin checkpointer: una corrida a medias se repite entera (los reintentos son
de la cola) y solo el último nodo escribe. Diagrama generado: `docs/rfp/design.es.md`.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Send
from nexova_shared.rfp import DepartmentId, RunOutcome

from . import documents
from .classify import classify
from .conflicts import find_conflicts
from .handoff import AnalysisRecord, analysis_record
from .llm import Model
from .metadata import extract_metadata
from .orchestrate import orchestrate
from .readability_metrics import DISCARDED, measure_readability
from .state import RfpState, WorkerState
from .synthesize import synthesize
from .workers import SharedMetadata, WorkOrder, agent_name, run_worker

CONVERT = "convert"
CLASSIFY = "classify"
DISCARD = "discard"
EXTRACT_METADATA = "extract_metadata"
READABILITY = "readability"
ORCHESTRATE = "orchestrate"
WORKERS = {department: agent_name(department) for department in DepartmentId}
SYNTHESIZE = "synthesize"
PERSIST_AND_HANDOFF = "persist_and_handoff"
NODE_NAMES = (CONVERT, CLASSIFY, DISCARD, EXTRACT_METADATA, READABILITY, ORCHESTRATE, *WORKERS.values(), SYNTHESIZE, PERSIST_AND_HANDOFF)

TRUNCATED_QUESTION = (
    "El documento es más largo de lo que lee el análisis automático: la parte final no se ha analizado y hay que revisarla a mano."
)

Node = Callable[[Any], dict]
# Envuelve cada nodo antes de añadirlo (el trace); por defecto, sin envoltorio.
NodeWrapper = Callable[[str, Node], Node]


class Persist(Protocol):
    """Guarda el análisis y cambia el estado del ticket, en una transacción."""

    def __call__(self, ticket_id: str, record: AnalysisRecord) -> None: ...


@dataclass(frozen=True, slots=True)
class Tools:
    """Lo que el grafo usa de fuera."""

    read_document: Callable[[str], str]
    model: Model
    persist: Persist


class GraphStructureError(ValueError):
    """El grafo no se puede compilar o tiene un nodo al que no se llega."""


def _unwrapped(_name: str, node: Node) -> Node:
    return node


def make_nodes(tools: Tools) -> dict[str, Node]:
    def convert(state: RfpState) -> dict:
        markdown = tools.read_document(state["ticket_id"])
        text = markdown[:documents.MAX_ANALYSED_CHARS]
        return {"text": text, "size": documents.measure(markdown), "fragments": documents.split_fragments(text),
                "open_questions": [TRUNCATED_QUESTION] if len(text) < len(markdown) else []}

    def classify_document(state: RfpState) -> dict:
        classification = classify(tools.model, state["text"])
        return {"classification": classification, "open_questions": classification.open_questions}

    def discard(state: RfpState) -> dict:
        tools.persist(state["ticket_id"], analysis_record({**state, "readability_note": DISCARDED}, discarded=True))
        return {"outcome": RunOutcome.DISCARDED.value}

    def metadata(state: RfpState) -> dict:
        extracted, questions = extract_metadata(tools.model, state["text"])
        return {"metadata": extracted, "open_questions": questions}

    def readability(state: RfpState) -> dict:
        metrics, note = measure_readability(state["text"])
        return {"readability": metrics, "readability_note": note}

    def plan(state: RfpState) -> dict:
        result = orchestrate(tools.model, state["fragments"], state["metadata"])
        return {"assignments": result.assignments, "unmapped_requests": result.unmapped_requests, "open_questions": result.open_questions}

    def worker(state: WorkerState) -> dict:
        return {"findings": [run_worker(tools.model, state["order"])]}

    def synthesis(state: RfpState) -> dict:
        order = list(DepartmentId)
        findings = sorted(state.get("findings", []), key=lambda item: order.index(item.department_id))
        conflicts = find_conflicts(state["metadata"], findings)
        return {"conflicts": conflicts, "synthesis": synthesize(
            tools.model, state["metadata"], findings, state["unmapped_requests"], conflicts, state.get("open_questions", []))}

    def persist(state: RfpState) -> dict:
        tools.persist(state["ticket_id"], analysis_record(state, discarded=False))
        return {"outcome": RunOutcome.COMPLETED.value}

    return {CONVERT: convert, CLASSIFY: classify_document, DISCARD: discard, EXTRACT_METADATA: metadata, READABILITY: readability,
            ORCHESTRATE: plan, **{name: worker for name in WORKERS.values()}, SYNTHESIZE: synthesis, PERSIST_AND_HANDOFF: persist}


def route_after_classify(state: RfpState) -> str:
    return EXTRACT_METADATA if state["classification"].is_rfp else DISCARD


def route_to_workers(state: RfpState) -> list[Send] | str:
    """Un `Send` por departamento activo, con su encargo y nada más del documento."""
    metadata = state["metadata"]
    shared = SharedMetadata(client_name=metadata.client_name, client_hq=metadata.client_hq, currency=metadata.currency,
                            deadline=metadata.deadline, budget_range=metadata.budget_range)
    sends = []
    for assignment in state["assignments"]:
        fragments = [fragment for fragment in state["fragments"] if fragment.id in assignment.fragment_ids]
        order = WorkOrder(assignment.department_id, assignment.services, shared, fragments)
        sends.append(Send(WORKERS[assignment.department_id], WorkerState(order=order)))
    return sends or SYNTHESIZE


def build_graph(tools: Tools, *, wrap: NodeWrapper = _unwrapped) -> StateGraph:
    graph = StateGraph(RfpState)
    for name, node in make_nodes(tools).items():
        graph.add_node(name, wrap(name, node), input_schema=WorkerState if name in WORKERS.values() else RfpState)
    graph.add_edge(START, CONVERT)
    graph.add_edge(CONVERT, CLASSIFY)
    graph.add_conditional_edges(CLASSIFY, route_after_classify, [EXTRACT_METADATA, DISCARD])
    graph.add_edge(EXTRACT_METADATA, READABILITY)
    graph.add_edge(READABILITY, ORCHESTRATE)
    graph.add_conditional_edges(ORCHESTRATE, route_to_workers, [*WORKERS.values(), SYNTHESIZE])
    for worker in WORKERS.values():
        graph.add_edge(worker, SYNTHESIZE)
    graph.add_edge(SYNTHESIZE, PERSIST_AND_HANDOFF)
    graph.add_edge(PERSIST_AND_HANDOFF, END)
    graph.add_edge(DISCARD, END)
    return graph


def compile_graph(graph: StateGraph) -> CompiledStateGraph:
    """Compila y comprueba que a cada nodo se llega desde START (langgraph no lo comprueba)."""
    try:
        compiled = graph.compile()
    except ValueError as error:
        raise GraphStructureError(f"rfp_intake does not compile: {error}") from error
    drawn = compiled.get_graph()
    reached, pending = {START}, [START]
    while pending:
        origin = pending.pop()
        for edge in drawn.edges:
            if edge.source == origin and edge.target not in reached:
                reached.add(edge.target)
                pending.append(edge.target)
    unreachable = sorted(set(drawn.nodes) - reached)
    if unreachable:
        raise GraphStructureError(f"rfp_intake has unreachable nodes: {', '.join(unreachable)}")
    return compiled


def mermaid(compiled: CompiledStateGraph) -> str:
    return str(compiled.get_graph().draw_mermaid())
