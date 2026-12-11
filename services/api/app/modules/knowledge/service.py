"""La puerta de la API al RAG: `knowledge_rag.query()` (data/pipelines, en la imagen `/pipelines`).

La API no recupera ni genera: llama a `query()` y, si falla, traduce el fallo a un 503 con un
mensaje fijo. `knowledge_rag` se importa la primera vez que se usa, no al arrancar: sin las
variables del RAG (o con `RAG_TOP_K`/`RAG_MIN_SCORE` inválidas) la API arranca igual y solo
esta ruta responde 503 `knowledge_not_configured`.
"""

from collections.abc import Callable

from app.core.errors import KnowledgeUnavailableError, log_knowledge_failure

KnowledgeQuery = Callable[[str], str]


def rag_query(question: str) -> str:
    """`knowledge_rag.query(question)`. Es la que `create_app` deja en `app.state.knowledge_query`."""
    import knowledge_rag  # noqa: PLC0415 (diferida: ver el docstring del módulo)

    answer: str = knowledge_rag.query(question)
    return answer


def failure_reason(error: BaseException) -> str:
    """Una de `knowledge_rag.FAILURE_REASONS`. Nunca falla: ante la duda, `unavailable`."""
    try:
        import knowledge_index  # noqa: PLC0415

        if isinstance(error, knowledge_index.KnowledgeConfigError):
            return "config"  # también si la importación de knowledge_rag falló por la configuración
        import knowledge_rag  # noqa: PLC0415

        reason: str = knowledge_rag.failure_reason(error)
        return reason
    except Exception:  # noqa: BLE001 (clasificar nunca debe convertir el 503 en un 500)
        return "unavailable"


def unavailable(error: BaseException) -> KnowledgeUnavailableError:
    """Registra el fallo (clase, causa y estado HTTP; nunca el mensaje) y devuelve su 503."""
    reason = failure_reason(error)
    log_knowledge_failure(reason, error)
    return KnowledgeUnavailableError(reason)
