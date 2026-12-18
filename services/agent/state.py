"""Estado del grafo: lo mínimo para responder una pregunta, explícito y sin historial.

Una corrida es una sola pregunta: el endpoint no tiene sesión ni conversación, y cada corrida tiene
un `run_id` nuevo que es también su `thread_id` de checkpoint. Por eso no hay lista de mensajes:
guardar un historial sería memoria sin uso y datos de prospectos acumulados sin motivo
(`docs/agent/agent-design.md` §2).

Parte 2 (`docs/agent/tools-analysis.md` §4, I): tres claves más, las mínimas para enrutar y usar
una tool: `route` (la decisión validada del enrutador), `tool_result` (la entrada, la salida tipada
o la causa del fallo de la tool) y `tool_answer` (el texto de la parte de la tool, que
`combine_answers` une con la del RAG en una pregunta mixta).
"""

from typing import Literal, NotRequired, TypedDict

from agent.tools import IncidentQuery, InventoryQuery, ToolResult, UnsupportedFilter

# El mismo límite que `POST /knowledge/query` (`app/modules/knowledge/schemas.py`); lo comprueba
# `services/api/tests/test_agent_api.py`. Se repite aquí porque `agent` no importa `app`.
QUESTION_MAX_LENGTH = 500

Outcome = Literal["answered", "no_information", "invalid_question", "tool_fallback"]
QuestionError = Literal["question_empty", "question_too_long"]
# Las fuentes que puede usar una corrida: la base de conocimiento (RAG) y las dos tools.
Source = Literal["knowledge", "incidents", "inventory"]
SOURCES: tuple[Source, ...] = ("knowledge", "incidents", "inventory")
# La regla que elige la ruta cuando el modelo del enrutador no da una decisión utilizable.
FallbackRule = Literal["incident_reference", "knowledge"]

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


class RouteDecision(TypedDict):
    """La decisión del enrutador, ya validada (nunca el texto bruto del modelo).

    - `sources`: en el orden en que se usan; como mucho una tool, y siempre antes que `knowledge`.
    - `incident_query` / `inventory_query`: los argumentos validados de la tool elegida; `None` si
      no se eligió o si se descartó su referencia (la tool responde `no_reference`) o todos sus
      criterios (`unsupported_filter`).
    - `unsupported_filters`: los criterios de la pregunta que el gestor de incidencias no tiene.
    - `knowledge_question`: la parte de conocimiento de una pregunta mixta; `None` si la ruta es
      solo de conocimiento (entonces el RAG recibe la pregunta original, como en la Parte 1).
    - `router_fallback`: el modelo falló, agotó el tiempo o devolvió algo inválido, y la ruta la eligió
      una regla fija. `fallback_reason` dice por qué y `fallback_rule`, qué regla: `incident_reference`
      (la pregunta lleva la referencia de una incidencia → `incidents`) o `knowledge` (no la lleva).
    - `discarded`: lo que propuso el modelo y la validación quitó.
    """

    sources: list[Source]
    incident_query: IncidentQuery | None
    inventory_query: InventoryQuery | None
    knowledge_question: str | None
    unsupported_filters: list[UnsupportedFilter]
    router_fallback: bool
    fallback_reason: str | None
    fallback_rule: FallbackRule | None
    discarded: list[str]


class AgentState(TypedDict):
    """`run_id` y `question` entran; el resto lo escriben los nodos."""

    run_id: str
    question: str
    route: NotRequired[RouteDecision | None]
    tool_result: NotRequired[ToolResult | None]
    tool_answer: NotRequired[str | None]
    chunks: NotRequired[list[Chunk]]
    answer: NotRequired[str | None]
    outcome: NotRequired[Outcome | None]
    error: NotRequired[QuestionError | None]
