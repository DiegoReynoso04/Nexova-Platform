"""Fallos del pipeline y su causa, de un vocabulario cerrado (`nexova_shared.rfp.FailureCause`).

`failure_cause` clasifica cualquier excepción por su tipo, nunca por su texto: los errores
del SDK pueden llevar la URL del proveedor o el cuerpo de su respuesta. Solo se reintenta lo
transitorio (429, timeout, proveedor o base caídos): repetir un PDF ilegible o una
configuración que falta daría lo mismo.
"""

from __future__ import annotations

from nexova_shared.rfp import FailureCause

# Lo que el gateway pide tras un 429 (medido en el Hito 7) si no manda `Retry-After`.
RATE_LIMIT_RETRY_AFTER_SECONDS = 60
TRANSIENT_CAUSES = frozenset({
    FailureCause.RATE_LIMITED, FailureCause.TIMEOUT, FailureCause.LLM_UNAVAILABLE, FailureCause.STORAGE,
})


class PipelineError(Exception):
    """Fallo con causa conocida. El mensaje es fijo: nunca lleva texto de la RFP ni del proveedor."""

    cause = FailureCause.INTERNAL


class ConversionError(PipelineError):
    """El PDF no existe o no se puede convertir a Markdown."""

    cause = FailureCause.CONVERSION


class EmptyDocumentError(PipelineError):
    """El PDF no tiene texto extraíble (p. ej. un escaneado: no hay OCR)."""

    cause = FailureCause.EMPTY_DOCUMENT


class InvalidAgentOutputError(PipelineError):
    """Un agente devolvió dos veces algo que no es el JSON de su esquema."""

    cause = FailureCause.INVALID_AGENT_OUTPUT

    def __init__(self, agent: str, problem: str) -> None:
        super().__init__(f"agent {agent} returned an invalid output: {problem}")
        self.agent = agent


def _chain(error: BaseException) -> list[BaseException]:
    seen: list[BaseException] = []
    pending: list[BaseException | None] = [error]
    while pending:
        current = pending.pop()
        if current is None or current in seen:
            continue
        seen.append(current)
        pending += [current.__cause__, None if current.__suppress_context__ else current.__context__]
    return seen


def _class_names(error: BaseException) -> set[str]:
    return {cls.__name__ for cls in type(error).__mro__}


def failure_cause(error: BaseException) -> FailureCause:
    """Por nombre de clase y no por importación: este módulo se carga sin el SDK ni SQLAlchemy."""
    if isinstance(error, PipelineError):
        return error.cause
    names = _class_names(error)
    if "SoftTimeLimitExceeded" in names:
        return FailureCause.TIME_LIMIT
    if "KnowledgeConfigError" in names:
        return FailureCause.CONFIG
    if "RateLimitError" in names:
        return FailureCause.RATE_LIMITED
    if "SQLAlchemyError" in names:
        return FailureCause.STORAGE
    chain = set().union(*(_class_names(item) for item in _chain(error)))
    if chain & {"APITimeoutError", "TimeoutException", "TimeoutError"}:
        return FailureCause.TIMEOUT
    if names & {"AuthenticationError", "PermissionDeniedError", "NotFoundError"}:
        return FailureCause.CONFIG
    if names & {"APIConnectionError", "InternalServerError"}:
        return FailureCause.LLM_UNAVAILABLE
    if "OSError" in names:
        return FailureCause.STORAGE
    return FailureCause.INTERNAL


def is_transient(error: BaseException) -> bool:
    """`OSError` es disco (permisos, ruta): repetir no lo arregla. El resto de `storage` es la base."""
    cause = failure_cause(error)
    if cause is FailureCause.STORAGE:
        return bool(_class_names(error) & {"OperationalError", "InterfaceError", "TimeoutError"}) and "SQLAlchemyError" in _class_names(error)
    return cause in TRANSIENT_CAUSES


def retry_after_seconds(error: BaseException) -> int | None:
    """Cuánto pide esperar un 429: su `Retry-After`, con el mismo tope que el valor por defecto."""
    if failure_cause(error) is not FailureCause.RATE_LIMITED:
        return None
    headers = getattr(getattr(error, "response", None), "headers", None) or {}
    value = str(headers.get("retry-after", "")).strip()
    return min(int(value), RATE_LIMIT_RETRY_AFTER_SECONDS) if value.isdigit() else RATE_LIMIT_RETRY_AFTER_SECONDS
