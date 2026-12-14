"""`POST /agent/query`: pregunta comercial → respuesta del agente LangGraph (Hito 8; SPECS Parte L).

- Bearer, cualquier rol (lo exige `create_app` al incluir el router), como `/knowledge/query`.
- Handler `def` (threadpool): el grafo es síncrono y tarda segundos.
- Sin lógica de negocio: solo ejecuta el runner de `app.state.agent_runner` (el grafo compilado al
  arrancar). Cualquier fallo → el mismo 503 que `/knowledge/query` (`knowledge.service.unavailable`),
  sin URL, modelo ni traza; el trace de la corrida guarda el nodo y la clase del error.
- Parte 2: el fallo de una tool (gestor de incidencias o inventario caído, lento o sin el registro) o
  del enrutador **no** llega aquí: el grafo lo resuelve con una respuesta honesta (200) o con la ruta
  de conocimiento, y el trace guarda la causa. El 503 queda para el RAG, como en la Parte 1.
- `Cache-Control: no-store`.
"""

from fastapi import APIRouter, Request, Response

from agent.runner import AgentRunner
from agent.state import QUESTION_ERRORS

from app.core.errors import ApiError
from app.modules.agent.schemas import AgentAnswer, AgentQuestion
from app.modules.knowledge.router import NO_STORE
from app.modules.knowledge.service import unavailable

router = APIRouter(prefix="/agent", tags=["agent"])


@router.post(
    "/query",
    response_model=AgentAnswer,
    responses={
        401: {"description": "Sin token o con uno no válido."},
        422: {"description": "Pregunta vacía, de más de 500 caracteres o con campos no previstos."},
        503: {
            "description": (
                "Los mismos que `POST /knowledge/query`: `knowledge_not_configured`, `knowledge_rate_limited` "
                "(con `Retry-After`), `knowledge_timeout`, `knowledge_unavailable` o `knowledge_generation_failed`."
            )
        },
    },
)
def ask_agent(body: AgentQuestion, request: Request, response: Response) -> AgentAnswer:
    response.headers["Cache-Control"] = NO_STORE
    runner: AgentRunner = request.app.state.agent_runner
    try:
        result = runner.run(body.question)
    except Exception as error:  # noqa: BLE001 (cualquier fallo del grafo es un 503, nunca un 200 vacío)
        raise unavailable(error) from None
    if result.answer is None:
        # Inalcanzable por HTTP: Pydantic ya rechazó con 422 lo que el nodo `receive_question` rechaza.
        raise ApiError(422, "validation_error", QUESTION_ERRORS[result.error or "question_empty"])
    return AgentAnswer(answer=result.answer, run_id=result.run_id)
