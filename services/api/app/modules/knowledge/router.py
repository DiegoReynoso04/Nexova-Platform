"""`POST /knowledge/query`: pregunta comercial → respuesta del RAG (Hito 7; SPECS Parte K).

- Bearer, cualquier rol (lo exige `create_app` al incluir el router).
- El handler es `def`, no `async def`: `query()` es síncrona y tarda segundos (embedding,
  Qdrant y generación), así que FastAPI la ejecuta en su threadpool y el bucle de eventos
  sigue atendiendo otras peticiones mientras tanto.
- No recupera ni genera nada: solo llama a `app.state.knowledge_query` (`knowledge_rag.query`;
  los tests la sustituyen). Cualquier fallo → 503 con un mensaje fijo en español, sin URL, modelo
  ni traza; el detalle técnico va al log del servidor (`core/errors.py`).
- `Cache-Control: no-store`: cada respuesta se genera para una pregunta y no se reutiliza.
"""

from fastapi import APIRouter, Request, Response

from app.modules.knowledge.schemas import KnowledgeAnswer, KnowledgeQuestion
from app.modules.knowledge.service import KnowledgeQuery, unavailable

router = APIRouter(prefix="/knowledge", tags=["knowledge"])

NO_STORE = "no-store"


@router.post(
    "/query",
    response_model=KnowledgeAnswer,
    responses={
        401: {"description": "Sin token o con uno no válido."},
        422: {"description": "Pregunta vacía, de más de 500 caracteres o con campos no previstos."},
        503: {
            "description": (
                "El RAG no está configurado (`knowledge_not_configured`), el proveedor limita la frecuencia "
                "(`knowledge_rate_limited`, con `Retry-After`), no responde a tiempo (`knowledge_timeout`), "
                "no está disponible (`knowledge_unavailable`) o no genera una respuesta válida "
                "(`knowledge_generation_failed`)."
            )
        },
    },
)
def ask_knowledge_base(body: KnowledgeQuestion, request: Request, response: Response) -> KnowledgeAnswer:
    response.headers["Cache-Control"] = NO_STORE
    query: KnowledgeQuery = request.app.state.knowledge_query
    try:
        answer = query(body.question)
    except Exception as error:  # noqa: BLE001 (cualquier fallo del RAG es un 503, nunca un 200 vacío)
        raise unavailable(error) from None
    return KnowledgeAnswer(answer=answer)
