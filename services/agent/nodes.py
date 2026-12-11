"""Nodos del grafo y funciones de enrutado. Cada nodo tiene una sola responsabilidad.

- `receive_question`: normaliza la pregunta y la valida (vacía o demasiado larga → `error`).
- `retrieve`: `knowledge_rag.retrieve(question)` y guarda los chunks.
- `generate`: `knowledge_rag.generate_answer(question, chunks)` con los chunks ya recuperados.
- `no_information`: respuesta fija, sin llamar al modelo.
- `invalid_question`: cierra la corrida con el error de la pregunta.

Ningún nodo llama a `knowledge_rag.query()`: recuperar y generar son pasos separados del grafo, y
`query()` los repetiría juntos. `knowledge_rag` se importa la primera vez que un nodo lo necesita
(`load_knowledge_rag`), no al importar este módulo: compilar el grafo no lee la configuración del RAG.
Los errores de `retrieve()` y `generate_answer()` se propagan tal cual; quien ejecuta el grafo los
clasifica con `knowledge_rag.failure_reason()` (en la API, el 503 de `app/modules/knowledge`).
"""

import re
from collections.abc import Callable, Mapping
from typing import Any, Literal, Protocol

from agent.state import NO_INFORMATION_ANSWER, QUESTION_MAX_LENGTH, AgentState, Chunk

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


def make_retrieve(load_rag: RagLoader) -> Callable[[AgentState], dict]:
    def retrieve(state: AgentState) -> dict:
        chunks = [as_chunk(raw) for raw in load_rag().retrieve(state["question"])]
        return {"chunks": chunks}

    return retrieve


def make_generate(load_rag: RagLoader) -> Callable[[AgentState], dict]:
    def generate(state: AgentState) -> dict:
        context = [dict(chunk) for chunk in state.get("chunks", [])]
        answer = load_rag().generate_answer(state["question"], context)
        return {"answer": answer, "outcome": "answered"}

    return generate


def no_information(state: AgentState) -> dict:
    return {"answer": NO_INFORMATION_ANSWER, "outcome": "no_information"}


def invalid_question(state: AgentState) -> dict:
    return {"answer": None, "outcome": "invalid_question"}


# --- Enrutado: leen el estado y eligen el siguiente nodo -------------------------------------


def route_after_question(state: AgentState) -> Literal["retrieve", "invalid_question"]:
    return "invalid_question" if state.get("error") else "retrieve"


def route_after_retrieve(state: AgentState) -> Literal["generate", "no_information"]:
    return "generate" if state.get("chunks") else "no_information"
