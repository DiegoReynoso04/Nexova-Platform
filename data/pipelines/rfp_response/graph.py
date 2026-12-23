"""El grafo `rfp_response`: del handoff de la Parte 1 al de la Parte 3.

    START → load_handoff → assign ─┬─(Send, uno por sección sin terminar, en paralelo)─→ section_* ─┐
                                   └─(ninguna)──────────────────────────────────────→ synthesize_p3 → END

Cada `section_*` ejecuta el subgrafo de su departamento (`section_graph.py`) y **no deja que su fallo
llegue a los demás**: lo devuelve. Con todas las secciones acabadas, `synthesize_p3` lanza el primer
fallo, si lo hubo, y la cola repite la corrida, que solo retoma lo que falta.

Sin checkpointer: el progreso está en `rfp_section_iterations`. Diagrama: `docs/rfp/response-design.es.md`.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from operator import add
from typing import Annotated, Required, TypedDict

from app.modules.rfp.handoff import HandoffPayload
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Send
from nexova_shared.rfp import DepartmentId, FailureCause
from rfp_intake.errors import failure_cause, is_transient
from rfp_intake.store import LostTicketError

from .handoff import read_handoff, synthesize
from .section import SectionOrder, section_orders
from .section_graph import Node, NodeWrapper, SectionState, Tools, build_section_graph
from .store import StoredSection

LOAD_HANDOFF = "load_handoff"
ASSIGN = "assign"
SECTIONS = {department: f"section_{department.value}" for department in DepartmentId}
SYNTHESIZE_P3 = "synthesize_p3"
NODE_NAMES = (LOAD_HANDOFF, ASSIGN, *SECTIONS.values(), SYNTHESIZE_P3)
STEPS_PER_ITERATION = 3  # generar, evaluar y juntar


class GraphStructureError(ValueError):
    """El grafo no se puede compilar o tiene un nodo al que no se llega."""


@dataclass(frozen=True, slots=True)
class SectionResult:
    department_id: DepartmentId
    error: Exception | None = None


class ResponseState(TypedDict, total=False):
    ticket_id: Required[str]
    handoff: HandoffPayload
    sections: Mapping[DepartmentId, StoredSection]
    pending: list[SectionOrder]
    # Lo único que escriben varios nodos: una entrada por sección.
    results: Annotated[list[SectionResult], add]


class SectionTask(TypedDict):
    """Lo que recibe una rama: su encargo y su progreso, nada de los demás departamentos."""

    order: SectionOrder
    stored: StoredSection


def _unwrapped(_name: str, node: Node) -> Node:
    return node


def _first_state(task: SectionTask) -> SectionState:
    """Al retomar una sección, sigue desde su última iteración evaluada, con su feedback."""
    stored = task["stored"]
    state = SectionState(order=task["order"], iteration=stored.iteration)
    if stored.evaluation is not None:
        state["previous_text"], state["feedback"] = stored.draft, stored.evaluation.feedback_for_generator
    return state


def make_nodes(tools: Tools, wrap_section: Mapping[DepartmentId, NodeWrapper] | None = None) -> dict[str, Node]:
    def load_handoff(_state: ResponseState) -> dict:
        loaded = tools.run.load()
        return {"handoff": read_handoff(loaded.handoff), "sections": loaded.sections}

    def assign(state: ResponseState) -> dict:
        """Un encargo por departamento activo del handoff, y solo esos. Sin LLM."""
        sections = state["sections"]
        return {"pending": [order for order in section_orders(state["handoff"])
                            if not sections.get(order.department_id, StoredSection(order.department_id)).finished]}

    def section(department_id: DepartmentId) -> Node:
        graph = compile_graph(build_section_graph(department_id, tools, wrap=(wrap_section or {}).get(department_id, _unwrapped)))
        limit = STEPS_PER_ITERATION * tools.max_iterations + 5

        def run_section(state: SectionTask) -> dict:
            try:
                graph.invoke(_first_state(state), {"recursion_limit": limit})
            except LostTicketError:
                raise  # el ticket es de otra corrida: esta entera deja de escribir
            except Exception as error:
                if failure_cause(error) is FailureCause.TIME_LIMIT:
                    raise
                return {"results": [SectionResult(department_id, error)]}
            return {"results": [SectionResult(department_id)]}

        return run_section

    def synthesize_p3(state: ResponseState) -> dict:
        errors = [result.error for result in state.get("results", []) if result.error is not None]
        if errors:  # uno pasajero va primero: la corrida se puede repetir
            raise next((error for error in errors if is_transient(error)), errors[0])
        tools.run.finish(synthesize(state["handoff"], tools.run.load().sections))
        return {}

    return {LOAD_HANDOFF: load_handoff, ASSIGN: assign, **{name: section(department) for department, name in SECTIONS.items()},
            SYNTHESIZE_P3: synthesize_p3}


def route_to_sections(state: ResponseState) -> list[Send] | str:
    sends = [Send(SECTIONS[order.department_id], SectionTask(
        order=order, stored=state["sections"].get(order.department_id, StoredSection(order.department_id)))) for order in state["pending"]]
    return sends or SYNTHESIZE_P3


def build_graph(tools: Tools, *, wrap: NodeWrapper = _unwrapped, wrap_section: Mapping[DepartmentId, NodeWrapper] | None = None) -> StateGraph:
    graph = StateGraph(ResponseState)
    for name, node in make_nodes(tools, wrap_section).items():
        graph.add_node(name, wrap(name, node), input_schema=SectionTask if name in SECTIONS.values() else ResponseState)
    graph.add_edge(START, LOAD_HANDOFF)
    graph.add_edge(LOAD_HANDOFF, ASSIGN)
    graph.add_conditional_edges(ASSIGN, route_to_sections, [*SECTIONS.values(), SYNTHESIZE_P3])
    for name in SECTIONS.values():
        graph.add_edge(name, SYNTHESIZE_P3)
    graph.add_edge(SYNTHESIZE_P3, END)
    return graph


def compile_graph(graph: StateGraph) -> CompiledStateGraph:
    """Compila y comprueba que a cada nodo se llega desde START (langgraph no lo comprueba)."""
    try:
        compiled = graph.compile()
    except ValueError as error:
        raise GraphStructureError(f"rfp_response does not compile: {error}") from error
    drawn = compiled.get_graph()
    reached, pending = {START}, [START]
    while pending:
        origin = pending.pop()
        for edge in drawn.edges:
            if edge.source == origin and edge.target not in reached:
                reached.add(edge.target)
                pending.append(edge.target)
    if unreachable := sorted(set(drawn.nodes) - reached):
        raise GraphStructureError(f"rfp_response has unreachable nodes: {', '.join(unreachable)}")
    return compiled


def mermaid(compiled: CompiledStateGraph) -> str:
    return str(compiled.get_graph().draw_mermaid())
