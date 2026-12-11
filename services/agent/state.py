"""Estado del grafo: lo mínimo para responder una pregunta, explícito y sin historial.

Una corrida es una sola pregunta (Parte 1): el endpoint no tiene sesión ni conversación, y cada
corrida tiene un `run_id` nuevo que es también su `thread_id` de checkpoint. Por eso no hay lista de
mensajes: guardar un historial sería memoria sin uso y datos de prospectos acumulados sin motivo
(`docs/agent/agent-design.md` §2).
"""

from typing import Literal, NotRequired, TypedDict

# El mismo límite que `POST /knowledge/query` (`app/modules/knowledge/schemas.py`); lo comprueba
# `services/api/tests/test_agent_api.py`. Se repite aquí porque `agent` no importa `app`.
QUESTION_MAX_LENGTH = 500

Outcome = Literal["answered", "no_information", "invalid_question"]
QuestionError = Literal["question_empty", "question_too_long"]

# Texto de cada error de pregunta, para quien llame al grafo directamente (la API valida antes con 422).
QUESTION_ERRORS: dict[str, str] = {
    "question_empty": "La pregunta está vacía.",
    "question_too_long": f"La pregunta supera los {QUESTION_MAX_LENGTH} caracteres.",
}

# Respuesta fija cuando ningún chunk supera el umbral: sin llamar al modelo (a diferencia de
# `/knowledge/query`, que le pasa el contexto vacío). Mismo arranque que la regla 7 del prompt del RAG
# y la misma línea «Fuentes: ninguna» de su regla 8.
NO_INFORMATION_ANSWER = (
    "La base de conocimiento no tiene información suficiente para responder a esta pregunta.\n\n"
    "Fuentes: ninguna"
)


class Chunk(TypedDict):
    """Un chunk recuperado: lo que `generate_answer()` necesita y lo que el trace resume."""

    source_document: str
    section: str
    chunk_index: int
    score: float
    text: str


class AgentState(TypedDict):
    """`run_id` y `question` entran; el resto lo escriben los nodos."""

    run_id: str
    question: str
    chunks: NotRequired[list[Chunk]]
    answer: NotRequired[str | None]
    outcome: NotRequired[Outcome | None]
    error: NotRequired[QuestionError | None]
