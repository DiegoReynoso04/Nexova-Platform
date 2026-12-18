"""Nodos del grafo y funciones de enrutado. Cada nodo tiene una sola responsabilidad.

- `receive_question`: normaliza la pregunta y la valida (vacía o demasiado larga → `error`).
- `retrieve`: `knowledge_rag.retrieve(question)` y guarda los chunks.
- `generate`: `knowledge_rag.generate_answer(question, chunks)` con los chunks ya recuperados.
- `no_information`: respuesta fija, sin llamar al modelo.
- `invalid_question`: cierra la corrida con el error de la pregunta.

Parte 2 (herramientas fuera del RAG; `docs/agent/tools-analysis.md`):

- `route_question`: el enrutador (`agent.router.decide`) elige las fuentes y los argumentos de la
  tool; nunca lanza (ante un fallo, la ruta de la Parte 1).
- `lookup_incidents` / `lookup_inventory`: llaman a su tool (`agent.tools`) con el lector inyectado
  y un límite de `TOOL_TIMEOUT_SECONDS`; guardan la salida tipada o la causa del fallo
  (`timeout`, `unavailable`, `not_found`, `no_reference`) y la clase del error. Nunca lanzan: un
  fallo de una tool no rompe la corrida.
- `compose_tool_answer`: la salida de la tool en texto, con una plantilla (`agent.answers`), sin LLM.
- `tool_fallback`: la respuesta fija y honesta de la causa, sin LLM.
- `combine_answers`: une la parte de la tool y la del RAG de una pregunta mixta, sin LLM.

En una pregunta mixta, `retrieve` y `generate` reciben la parte de conocimiento
(`route.knowledge_question`); en una de solo conocimiento, la pregunta original (Parte 1).

Ningún nodo llama a `knowledge_rag.query()`: recuperar y generar son pasos separados del grafo, y
`query()` los repetiría juntos. `knowledge_rag` se importa la primera vez que un nodo lo necesita
(`load_knowledge_rag`), no al importar este módulo: compilar el grafo no lee la configuración del RAG.
Los errores de `retrieve()` y `generate_answer()` se propagan tal cual; quien ejecuta el grafo los
clasifica con `knowledge_rag.failure_reason()` (en la API, el 503 de `app/modules/knowledge`).
"""

import re
from collections.abc import Callable, Mapping
from typing import Any, Literal, Protocol

from agent import answers, router, tools
from agent.state import NO_INFORMATION_ANSWER, QUESTION_MAX_LENGTH, AgentState, Chunk
from agent.tools import (
    TOOL_TIMEOUT_SECONDS,
    IncidentQuery,
    IncidentReader,
    InventoryQuery,
    InventoryReader,
    ToolName,
    ToolNotConfiguredError,
    ToolResult,
    ToolTimeoutError,
    call_with_timeout,
)

_WHITESPACE = re.compile(r"\s+")


class RagSteps(Protocol):
    """Los dos pasos del RAG que usa el grafo: `knowledge_rag` cumple este protocolo tal cual."""

    def retrieve(self, query: str) -> list[dict]: ...

    def generate_answer(self, question: str, context: list[dict]) -> str: ...


RagLoader = Callable[[], RagSteps]


def load_knowledge_rag() -> RagSteps:
    """El módulo `knowledge_rag` (data/pipelines; `/pipelines` en la imagen), importado al usarlo."""
    import knowledge_rag  # noqa: PLC0415 (diferida: compilar no debe requerir la configuración del RAG)

    return knowledge_rag  # type: ignore[return-value]


def normalize_question(value: object) -> str:
    """Sin espacios en los extremos y con cada racha de espacios o saltos de línea como un espacio."""
    return _WHITESPACE.sub(" ", value).strip() if isinstance(value, str) else ""


def as_chunk(raw: Mapping[str, Any]) -> Chunk:
    """Lo que el grafo guarda de un resultado de `retrieve()`: sin `company` ni `language`."""
    return Chunk(
        source_document=str(raw["source_document"]),
        section=str(raw["section"]),
        chunk_index=int(raw["chunk_index"]),
        score=float(raw["score"]),
        text=str(raw["text"]),
    )


# --- Nodos ----------------------------------------------------------------------------------


def receive_question(state: AgentState) -> dict:
    question = normalize_question(state.get("question"))
    if not question:
        return {"question": question, "error": "question_empty"}
    if len(question) > QUESTION_MAX_LENGTH:
        return {"question": question, "error": "question_too_long"}
    return {"question": question, "error": None}


def knowledge_question(state: AgentState) -> str:
    """La pregunta que recibe el RAG: la parte de conocimiento de una mixta o, si no, la original."""
    route = state.get("route") or {}
    return route.get("knowledge_question") or state["question"]


def make_retrieve(load_rag: RagLoader) -> Callable[[AgentState], dict]:
    def retrieve(state: AgentState) -> dict:
        chunks = [as_chunk(raw) for raw in load_rag().retrieve(knowledge_question(state))]
        return {"chunks": chunks}

    return retrieve


def make_generate(load_rag: RagLoader) -> Callable[[AgentState], dict]:
    def generate(state: AgentState) -> dict:
        context = [dict(chunk) for chunk in state.get("chunks", [])]
        answer = load_rag().generate_answer(knowledge_question(state), context)
        return {"answer": answer, "outcome": "answered"}

    return generate


def no_information(state: AgentState) -> dict:
    return {"answer": NO_INFORMATION_ANSWER, "outcome": "no_information"}


def invalid_question(state: AgentState) -> dict:
    return {"answer": None, "outcome": "invalid_question"}


# --- Enrutador y nodos de las tools (Parte 2) -------------------------------------------------


def make_route_question(route_model: router.RouteModel, *,
                        timeout: float = router.ROUTER_TIMEOUT_SECONDS) -> Callable[[AgentState], dict]:
    def route_question(state: AgentState) -> dict:
        return {"route": router.decide(state["question"], route_model, timeout)}

    return route_question


def _names_one_record(tool: ToolName, query: IncidentQuery | InventoryQuery) -> bool:
    """La pregunta señala un registro concreto (id, prefijo o producto): 0 resultados es `not_found`.

    Una consulta de incidencias solo con filtros que no encuentra nada es una respuesta («no hay
    ninguna…»), no un fallo."""
    if tool == "inventory":
        return True
    return bool(query.get("incident_id") or query.get("id_prefix"))


def run_tool(tool: ToolName, query: IncidentQuery | InventoryQuery | None, reader: object | None,
             lookup: Callable[[Any, Any], Any], timeout: float,
             without_query: tools.ToolFailureCause = "no_reference") -> ToolResult:
    """Llama a una tool con su límite de tiempo y devuelve su `ToolResult`. Nunca lanza.

    Con `query=None` no hay nada que consultar, y la causa es `without_query`."""

    def failed(cause: tools.ToolFailureCause, error: BaseException | None) -> ToolResult:
        return ToolResult(tool=tool, input=query, output=None, cause=cause,
                          error_class=None if error is None else type(error).__name__)

    if query is None:
        return failed(without_query, None)
    if reader is None:
        return failed("unavailable", ToolNotConfiguredError(f"sin lector para {tool}"))
    try:
        output = call_with_timeout(lambda: lookup(reader, query), timeout)
    except ToolTimeoutError as error:
        return failed("timeout", error)
    except Exception as error:  # noqa: BLE001 (un fallo del servicio es el fallback, nunca un 503)
        return failed("unavailable", error)
    cause = "not_found" if not output["found"] and _names_one_record(tool, query) else None
    return ToolResult(tool=tool, input=query, output=output, cause=cause, error_class=None)


def make_lookup_incidents(reader: IncidentReader | None, *,
                          timeout: float = TOOL_TIMEOUT_SECONDS) -> Callable[[AgentState], dict]:
    def lookup_incidents(state: AgentState) -> dict:
        route = state.get("route") or {}
        without_query = "unsupported_filter" if route.get("unsupported_filters") else "no_reference"
        return {"tool_result": run_tool("incidents", route.get("incident_query"), reader, tools.lookup_incidents, timeout,
                                        without_query)}

    return lookup_incidents


def make_lookup_inventory(reader: InventoryReader | None, *,
                          timeout: float = TOOL_TIMEOUT_SECONDS) -> Callable[[AgentState], dict]:
    def lookup_inventory(state: AgentState) -> dict:
        query = (state.get("route") or {}).get("inventory_query")
        return {"tool_result": run_tool("inventory", query, reader, tools.lookup_inventory, timeout)}

    return lookup_inventory


def _unsupported(state: AgentState) -> list[tools.UnsupportedFilter]:
    return list((state.get("route") or {}).get("unsupported_filters") or [])


def compose_tool_answer(state: AgentState) -> dict:
    result = state["tool_result"]
    assert result is not None and result["output"] is not None and result["input"] is not None
    if result["tool"] == "incidents":
        text = answers.incidents_answer(result["input"], result["output"], _unsupported(state))  # type: ignore[arg-type]
    else:
        text = answers.inventory_answer(result["input"], result["output"])  # type: ignore[arg-type]
    return {"tool_answer": text, "answer": text, "outcome": "answered"}


def tool_fallback(state: AgentState) -> dict:
    result = state["tool_result"]
    assert result is not None and result["cause"] is not None
    if result["cause"] == "unsupported_filter":
        text = answers.unsupported_filter_answer(_unsupported(state))
    else:
        text = answers.fallback_answer(result["tool"], result["cause"])
    return {"tool_answer": text, "answer": text, "outcome": "tool_fallback"}


def combine_answers(state: AgentState) -> dict:
    """Une la parte de la tool (`tool_answer`) y la del RAG (`answer`). Si la tool falló, la corrida
    termina como `tool_fallback` aunque el RAG haya respondido: la pregunta no está respondida entera."""
    tool_answer, knowledge_answer = state.get("tool_answer"), state.get("answer")
    assert tool_answer is not None and knowledge_answer is not None
    tool_failed = (state.get("tool_result") or {}).get("cause") is not None
    outcome = "tool_fallback" if tool_failed else state.get("outcome")
    return {"answer": answers.combine(tool_answer, knowledge_answer), "outcome": outcome}


# --- Enrutado: leen el estado y eligen el siguiente nodo -------------------------------------


def route_after_question(state: AgentState) -> Literal["route_question", "invalid_question"]:
    return "invalid_question" if state.get("error") else "route_question"


def _sources(state: AgentState) -> list[str]:
    return list((state.get("route") or {}).get("sources") or ["knowledge"])


def route_after_routing(state: AgentState) -> Literal["lookup_incidents", "lookup_inventory", "retrieve"]:
    """La primera fuente de la decisión: una tool si la hay (va siempre primero) o el RAG."""
    first = _sources(state)[0]
    if first == "incidents":
        return "lookup_incidents"
    if first == "inventory":
        return "lookup_inventory"
    return "retrieve"


def route_after_retrieve(state: AgentState) -> Literal["generate", "no_information"]:
    return "generate" if state.get("chunks") else "no_information"


def route_after_lookup(state: AgentState) -> Literal["compose_tool_answer", "tool_fallback"]:
    result = state.get("tool_result") or {}
    return "tool_fallback" if result.get("cause") is not None else "compose_tool_answer"


def route_after_tool_answer(state: AgentState) -> Literal["retrieve", "__end__"]:
    """Tras la parte de la tool: el RAG si la decisión también pide conocimiento; si no, fin."""
    return "retrieve" if "knowledge" in _sources(state) else "__end__"


def route_after_knowledge_answer(state: AgentState) -> Literal["combine_answers", "__end__"]:
    """Tras la parte del RAG: unir con la de la tool si la hubo; si no, fin (la Parte 1)."""
    return "combine_answers" if state.get("tool_answer") is not None else "__end__"
