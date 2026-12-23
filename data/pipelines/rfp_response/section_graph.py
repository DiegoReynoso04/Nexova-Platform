"""El ciclo generador-evaluador de **un** departamento, como subgrafo propio.

    START → retrieve_policies → generate_<departamento> → ┬→ readability ┐
                                       ▲                  ├→ relevance   ┼→ merge_evaluation ─┬─(pasa)──→ END
                                       │                  └→ compliance  ┘                    ├─(agota)─→ END
                                       └──────────(falla y quedan iteraciones)────────────────┘

Los tres evaluadores corren a la vez y cada uno escribe solo su clave del estado. `merge_evaluation`
espera a los tres, guarda la iteración y decide el estado de la sección; la arista condicional lo lee.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from operator import add
from typing import Annotated, Any, Protocol, TypedDict

from app.modules.rfp.evaluation import ComplianceResult, EvaluationResult, ReadabilityResult, RelevanceResult
from langgraph.graph import END, START, StateGraph
from nexova_shared.rfp import MAX_ITERATIONS, DepartmentId, FailureCause, SectionStatus
from rfp_intake.errors import failure_cause
from rfp_intake.llm import Model, ModelRequest

from .compliance import ComplianceInput, evaluate_compliance
from .generators import GENERATORS, SectionBrief
from .merge import merge_evaluation
from .policies import Excerpt, Retriever, retrieve_from_knowledge_base, usable_excerpts
from .readability_check import evaluate_readability
from .relevance import evaluate_relevance
from .section import Draft, SectionOrder
from .store import IterationRecord

logger = logging.getLogger("task_queue")

RETRIEVE_POLICIES = "retrieve_policies"
READABILITY = "readability"
RELEVANCE = "relevance"
COMPLIANCE = "compliance"
EVALUATORS = (READABILITY, RELEVANCE, COMPLIANCE)
MERGE_EVALUATION = "merge_evaluation"

Node = Callable[[Any], dict]
NodeWrapper = Callable[[str, Node], Node]


class Progress(Protocol):
    """Lo que el ciclo escribe (`store.ResponseRun`)."""

    def start_generation(self, department_id: DepartmentId, iteration: int) -> None: ...
    def start_evaluation(self, department_id: DepartmentId, iteration: int, draft: str) -> None: ...
    def save_iteration(self, record: IterationRecord) -> None: ...


@dataclass(frozen=True, slots=True)
class Tools:
    """Lo que los grafos usan de fuera."""

    model: Model
    run: Any  # ResponseRun
    retrieve: Retriever = retrieve_from_knowledge_base
    max_iterations: int = MAX_ITERATIONS


class SectionState(TypedDict, total=False):
    order: SectionOrder
    # La última iteración terminada al empezar; `generate` la sube.
    iteration: int
    previous_text: str | None
    feedback: str | None
    excerpts: tuple[Excerpt, ...]
    policies_error: str | None
    draft: Draft
    started: float
    # Llamadas al modelo de la sección y las que había al empezar la iteración.
    llm_calls: Annotated[int, add]
    calls_before: int
    readability: ReadabilityResult
    relevance: RelevanceResult
    compliance: ComplianceResult
    evaluation: EvaluationResult
    section_status: SectionStatus


class ReadabilityState(TypedDict):
    order: SectionOrder
    iteration: int
    draft: Draft


class EvaluatorState(ReadabilityState):
    """Lo mismo para los otros dos: ningún evaluador ve lo que dicen los demás."""


class _Counter:
    """Cuenta las llamadas de un nodo, también las que se repiten por un JSON inválido."""

    def __init__(self, model: Model) -> None:
        self.model, self.calls = model, 0

    def __call__(self, request: ModelRequest) -> str:
        self.calls += 1
        return self.model(request)


def make_nodes(department_id: DepartmentId, tools: Tools) -> dict[str, Node]:
    generator = GENERATORS[department_id]

    def retrieve_policies(state: SectionState) -> dict:
        """La base de conocimiento es una ayuda: si no responde, el borrador sale sin ella."""
        try:
            chunks = tools.retrieve(generator.policy_question)
        except Exception as error:
            if failure_cause(error) is FailureCause.TIME_LIMIT:
                raise
            logger.warning("rfp policies not available department=%s error_class=%s", department_id.value, type(error).__name__)
            return {"excerpts": (), "policies_error": type(error).__name__}
        return {"excerpts": tuple(usable_excerpts(chunks, state["order"].currency)), "policies_error": None}

    def generate(state: SectionState) -> dict:
        iteration, started, counter = state.get("iteration", 0) + 1, time.monotonic(), _Counter(tools.model)
        tools.run.start_generation(department_id, iteration)
        draft = generator.generate(counter, SectionBrief(order=state["order"], excerpts=state.get("excerpts", ()),
                                                         previous_text=state.get("previous_text"), feedback=state.get("feedback")))
        tools.run.start_evaluation(department_id, iteration, draft.text)
        return {"iteration": iteration, "draft": draft, "started": started, "llm_calls": counter.calls, "calls_before": state.get("llm_calls", 0)}

    def readability(state: ReadabilityState) -> dict:
        return {READABILITY: evaluate_readability(state["draft"].body)}

    def relevance(state: EvaluatorState) -> dict:
        counter = _Counter(tools.model)
        result = evaluate_relevance(counter, department_id, state["draft"].body, state["order"].key_aspects)
        return {RELEVANCE: result, "llm_calls": counter.calls}

    def compliance(state: EvaluatorState) -> dict:
        order, draft = state["order"], state["draft"]
        return {COMPLIANCE: evaluate_compliance(ComplianceInput(department_id, draft.body, order.currency, order.client_name,
                                                                (*order.facts(), *draft.source_texts)))}

    def merge(state: SectionState) -> dict:
        evaluation = merge_evaluation(department_id, state[READABILITY], state[RELEVANCE], state[COMPLIANCE])
        draft, iteration = state["draft"], state["iteration"]
        status = (SectionStatus.PASSED if evaluation.overall_pass
                  else SectionStatus.NEEDS_HUMAN_REVIEW if iteration >= tools.max_iterations else SectionStatus.GENERATING)
        tools.run.save_iteration(IterationRecord(
            iteration=iteration, draft=draft.text, sources=tuple(draft.sources), evaluation=evaluation, status=status,
            duration_ms=round((time.monotonic() - state["started"]) * 1000), llm_calls=state["llm_calls"] - state["calls_before"]))
        return {"evaluation": evaluation, "section_status": status, "previous_text": draft.text, "feedback": evaluation.feedback_for_generator}

    return {RETRIEVE_POLICIES: retrieve_policies, generator.agent: generate, READABILITY: readability, RELEVANCE: relevance,
            COMPLIANCE: compliance, MERGE_EVALUATION: merge}


def route_after_evaluation(state: SectionState) -> str:
    """Aprobada o agotada, la sección termina con su último borrador; si no, vuelve a su generador."""
    return state["section_status"].value


def build_section_graph(department_id: DepartmentId, tools: Tools, *, wrap: NodeWrapper = lambda _name, node: node) -> StateGraph:
    agent = GENERATORS[department_id].agent
    schemas = {READABILITY: ReadabilityState, RELEVANCE: EvaluatorState, COMPLIANCE: EvaluatorState}
    graph = StateGraph(SectionState)
    for name, node in make_nodes(department_id, tools).items():
        graph.add_node(name, wrap(name, node), input_schema=schemas.get(name, SectionState))
    graph.add_edge(START, RETRIEVE_POLICIES)
    graph.add_edge(RETRIEVE_POLICIES, agent)
    for evaluator in EVALUATORS:
        graph.add_edge(agent, evaluator)
    graph.add_edge(list(EVALUATORS), MERGE_EVALUATION)
    graph.add_conditional_edges(MERGE_EVALUATION, route_after_evaluation, {
        SectionStatus.PASSED.value: END, SectionStatus.NEEDS_HUMAN_REVIEW.value: END, SectionStatus.GENERATING.value: agent})
    return graph
