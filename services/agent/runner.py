"""Ejecuta el grafo compilado una vez por pregunta: checkpoint, trace en disco y liberación del hilo.

- Cada corrida tiene un `run_id` nuevo (uuid4), que es también su `thread_id` en el `InMemorySaver`.
- Al terminar, bien o mal, se leen los checkpoints del hilo (`get_state_history`) y van al trace
  (`checkpoints`); el trace se guarda en el `TraceStore` y **después** se borra el hilo del
  checkpointer (`delete_thread`): la memoria no crece con las corridas de la API, y lo que el
  checkpointer guardó de cada transición queda en el trace.
- Un fallo de un nodo se registra en el trace (nodo y clase) y se relanza tal cual, con una nota que
  lleva el `run_id` (`run_id_of`); quien llama lo clasifica (la API, con el 503 de `app/modules/knowledge`).
- Si no se puede escribir el trace (disco lleno, permisos), la respuesta no se pierde: queda una
  línea en el log con la clase del error.
"""

import logging
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph.state import CompiledStateGraph

from agent import nodes, router
from agent.graph import build_graph, compile_graph
from agent.state import Outcome, QuestionError
from agent.tools import TOOL_TIMEOUT_SECONDS, IncidentReader, InventoryReader
from agent.tracing import (
    DEFAULT_MAX_TRACES,
    TRACE_KEY,
    TraceRecorder,
    TraceStore,
    checkpoint_summary,
    rag_settings,
    trace_node,
)

logger = logging.getLogger("nexova.agent")


RUN_ID_NOTE = "agent run_id="


def run_id_of(error: BaseException) -> str | None:
    """El `run_id` de la corrida que lanzó `error` (lo añade `AgentRunner.run` como nota)."""
    notes = getattr(error, "__notes__", None) or []
    return next((note.removeprefix(RUN_ID_NOTE) for note in notes if note.startswith(RUN_ID_NOTE)), None)


@dataclass(frozen=True)
class RunResult:
    run_id: str
    answer: str | None
    outcome: Outcome
    error: QuestionError | None


class AgentRunner:
    def __init__(self, graph: CompiledStateGraph, store: TraceStore | None,
                 settings: Callable[[], Mapping[str, Any]] = rag_settings) -> None:
        self.graph = graph
        self.store = store
        self.settings = settings

    def run(self, question: str) -> RunResult:
        run_id = str(uuid.uuid4())
        recorder = TraceRecorder(run_id=run_id, question=question if isinstance(question, str) else "")
        config = {"configurable": {"thread_id": run_id, TRACE_KEY: recorder}}
        try:
            state = self.graph.invoke({"run_id": run_id, "question": question}, config)
        except Exception as error:
            self._finish(recorder, None, error)
            # Para consultar el trace del fallo (`run_id_of`): una nota, no el mensaje ni la clase.
            error.add_note(f"{RUN_ID_NOTE}{run_id}")
            raise
        self._finish(recorder, state, None)
        return RunResult(run_id=run_id, answer=state.get("answer"), outcome=state["outcome"], error=state.get("error"))

    def _finish(self, recorder: TraceRecorder, state: Mapping[str, Any] | None, error: BaseException | None) -> None:
        try:
            if self.store is not None:
                self.store.save(recorder.document(state, error, self.settings(), self._checkpoints(recorder.run_id)))
        except Exception as save_error:  # noqa: BLE001 (sin trace, la respuesta sigue valiendo)
            logger.warning("agent trace not saved: run_id=%s error=%s", recorder.run_id, type(save_error).__name__)
        finally:
            checkpointer = self.graph.checkpointer
            if isinstance(checkpointer, InMemorySaver):
                checkpointer.delete_thread(recorder.run_id)


    def _checkpoints(self, run_id: str) -> list[dict[str, Any]] | None:
        """Los checkpoints del hilo de la corrida, antes de borrarlo. `None` sin checkpointer o si no se leen."""
        if self.graph.checkpointer is None:
            return None
        try:
            return checkpoint_summary(self.graph.get_state_history({"configurable": {"thread_id": run_id}}))
        except Exception as read_error:  # noqa: BLE001 (sin checkpoints, el trace se guarda igual)
            logger.warning("agent checkpoints not read: run_id=%s error=%s", run_id, type(read_error).__name__)
            return None


def build_runner(traces_dir: Path | None, *, load_rag: nodes.RagLoader = nodes.load_knowledge_rag,
                 route_model: router.RouteModel = router.llm_route_model,
                 incidents: IncidentReader | None = None, inventory: InventoryReader | None = None,
                 tool_timeout: float = TOOL_TIMEOUT_SECONDS,
                 max_traces: int = DEFAULT_MAX_TRACES,
                 settings: Callable[[], Mapping[str, Any]] = rag_settings) -> AgentRunner:
    """El grafo del agente compilado con un `InMemorySaver` y el trace de cada nodo. No importa el RAG.

    `incidents` e `inventory` son los lectores de las tools (la API pasa los de
    `app/modules/agent/readers.py`); sin ellos, esas tools responden `unavailable`."""
    graph = compile_graph(
        build_graph(load_rag, route_model=route_model, incidents=incidents, inventory=inventory,
                    tool_timeout=tool_timeout, wrap=trace_node),
        checkpointer=InMemorySaver(),
    )
    store = TraceStore(traces_dir, max_traces) if traces_dir is not None else None
    return AgentRunner(graph, store, settings)
