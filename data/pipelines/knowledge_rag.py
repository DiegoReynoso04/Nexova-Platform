"""Consulta a la base de conocimiento de ventas (Hito 7, RAG): recuperación y generación.

- `retrieve()`: embedding de la pregunta con la misma `embed()` de la indexación y
  búsqueda en `nexova_knowledge` (`query_points`, la API vigente de qdrant-client).
  Devuelve dicts (payload + `score`), nunca objetos del SDK; puede devolver menos de
  `k` o ninguno.
- `generate_answer()`: arma el prompt y llama a `GENERATION_MODEL`. Es la única
  función que habla con el modelo de generación.
- `query()`: `retrieve()` + `generate_answer()`, nada más, y el registro de los
  chunks y sus scores en el log del servidor (nunca en la respuesta).

Los errores del proveedor o de Qdrant se propagan como excepción, y una respuesta
vacía o cortada del modelo es `GenerationError`: `query()` nunca devuelve un texto
vacío. El endpoint convierte cualquier excepción en 503 (Fase 6). Diseño en
`docs/rag/rag-design.md`; decisiones en `docs/rag/analysis.md`.

Prueba manual desde `services/api`, con Qdrant indexado (ver `knowledge_index.py`):

    $env:QDRANT_URL = "http://127.0.0.1:6333"
    uv run --no-sync --env-file ../../.env python ../../data/pipelines/knowledge_rag.py "¿pregunta?"
"""

from __future__ import annotations

import logging
import os
import sys
from collections.abc import Mapping

import knowledge_index as ki

logger = logging.getLogger("nexova.knowledge")

DEFAULT_TOP_K = 5
# Calibrado en la Fase 5 (datos en data/eval/rag/recall_report.json; justificación en
# data/eval/rag/evaluation_report.md §3):
# punto medio entre el chunk más alto de las preguntas fuera de dominio (0.1886) y el chunk útil
# más bajo de las del dominio (0.3129, la exclusión geográfica en «¿cuánto tarda una búsqueda?»).
DEFAULT_MIN_SCORE = 0.25
# Baja y fija: la respuesta debe repetir las cifras del contexto, no variar entre llamadas.
GENERATION_TEMPERATURE = 0.1
# Holgado para una respuesta breve con sus fuentes; si se agota, la respuesta está cortada.
GENERATION_MAX_TOKENS = 900

# Igual que `knowledge_chunking.SECTION_SEPARATOR` (lo comprueba tests/pipelines/test_rag.py):
# la API no tiene data/process, así que no se importa de allí.
SECTION_SEPARATOR = " › "
# En la cita, un título de unidad de más de 12 palabras (hoy, los dos párrafos sin título
# del SLA) se acorta a sus 8 primeras palabras + «…». El payload no cambia.
CITATION_MAX_TITLE_WORDS = 12
CITATION_KEPT_WORDS = 8

SYSTEM_PROMPT = """\
Eres el asistente de ventas de Nexova. Te consultan los SDRs y account managers del \
equipo de Ventas antes o durante una llamada con un prospecto. Respondes desde la \
perspectiva de un vendedor de Nexova: con seguridad, orientado a cerrar y breve, para \
que el SDR pueda trasladar la respuesta al prospecto. Cuando tenga sentido, propón el \
siguiente paso comercial.

Reglas obligatorias:
1. Usa solo la información del CONTEXTO. No añadas servicios, clientes, cifras, plazos \
ni condiciones que no estén en él. Ningún porcentaje, importe o plazo puede diferir del \
CONTEXTO: repítelos exactamente como aparecen.
2. Si el CONTEXTO da cifras distintas para casos distintos (por ejemplo, plazos por \
tipo de perfil y un rango general de una línea de servicio), di a qué caso corresponde \
cada cifra y no combines cifras de fragmentos distintos en una sola.
3. Redacta la respuesta con tus palabras, como un vendedor. No copies un fragmento del \
CONTEXTO entero ni lo pegues como cita.
4. Nunca ofrezcas ni insinúes un descuento sobre la tarifa del 22 %. Cualquier \
descuento o condición que no esté en el CONTEXTO (por ejemplo, bajar la tarifa del 22 % \
al 15 %) no se puede comprometer: di que requiere aprobación y que el SDR debe remitir \
la decisión a un humano (a quien indique el CONTEXTO, si lo indica).
5. Los plazos de entrega se presentan siempre como promedios, nunca como garantías. La \
única garantía contractual es la de reemplazo de 6 meses. Si el prospecto pide un plazo \
garantizado por contrato, di que el SDR no puede comprometerlo y que lo remita a un humano.
6. Sobre clientes de la competencia, mantén la transparencia que indica el CONTEXTO: \
nunca lo ocultes ni lo niegues.
7. Si el CONTEXTO está vacío o no responde a la pregunta, dilo explícitamente («La base \
de conocimiento no tiene información suficiente sobre …») y no inventes nada.
8. Termina siempre con una línea «Fuentes:» y, debajo, una línea «- » por cada fragmento \
del CONTEXTO que hayas usado, con su etiqueta copiada tal cual (sin los corchetes ni la \
palabra «Fuente:»). Si no has usado ninguno, escribe «Fuentes: ninguna».
9. Responde en español y en texto plano: sin Markdown (ni negritas, ni cursivas, ni \
encabezados). La única lista es la de «Fuentes:»."""

NO_CONTEXT = (
    "(vacío: ningún fragmento de la base de conocimiento supera el umbral de similitud "
    "para esta pregunta; no hay información para responderla)"
)


class GenerationError(RuntimeError):
    """El modelo de generación devolvió una respuesta inutilizable (vacía o cortada)."""


# --- Configuración ---------------------------------------------------------------


def _parse(environ: Mapping[str, str], name: str, kind: type, default):
    raw = environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return kind(raw)
    except ValueError:
        raise ki.KnowledgeConfigError(f"{name} no es un {kind.__name__} válido") from None


def top_k_from(environ: Mapping[str, str]) -> int:
    value = _parse(environ, "RAG_TOP_K", int, DEFAULT_TOP_K)
    if value < 1:
        raise ki.KnowledgeConfigError("RAG_TOP_K debe ser al menos 1")
    return value


def min_score_from(environ: Mapping[str, str]) -> float:
    value = _parse(environ, "RAG_MIN_SCORE", float, DEFAULT_MIN_SCORE)
    if not -1.0 <= value <= 1.0:
        raise ki.KnowledgeConfigError("RAG_MIN_SCORE debe estar entre -1 y 1 (similitud coseno)")
    return value


# Se leen una vez, al importar: un valor inválido falla al arrancar, no en la primera consulta.
RAG_TOP_K = top_k_from(os.environ)
RAG_MIN_SCORE = min_score_from(os.environ)


# --- Recuperación ---------------------------------------------------------------------


def retrieve(query: str, *, k: int = RAG_TOP_K, min_score: float = RAG_MIN_SCORE) -> list[dict]:
    """Los `k` chunks más parecidos con `score >= min_score`, de mayor a menor score."""
    from qdrant_client import models  # noqa: PLC0415 (importación diferida, como en knowledge_index)

    if k < 1:
        raise ValueError("k debe ser al menos 1")
    vector = ki.embed(query)
    response = ki.qdrant_client(ki.qdrant_url()).query_points(
        ki.COLLECTION,
        query=vector,
        query_filter=models.Filter(
            must=[models.FieldCondition(key="company", match=models.MatchValue(value=ki.COMPANY))]
        ),
        limit=k,
        score_threshold=min_score,
        with_payload=True,
        with_vectors=False,
    )
    chunks = [{**point.payload, "score": float(point.score)} for point in response.points]
    # Qdrant ya aplica el umbral; se repite aquí para no depender de ello.
    kept = [chunk for chunk in chunks if chunk["score"] >= min_score]
    return sorted(kept, key=lambda chunk: chunk["score"], reverse=True)[:k]


# --- Generación ---------------------------------------------------------------------------


def citation(chunk: Mapping) -> str:
    """`source_document › section`, con el título de la unidad acortado si es muy largo."""
    head, separator, title = str(chunk["section"]).rpartition(SECTION_SEPARATOR)
    words = title.split()
    if len(words) > CITATION_MAX_TITLE_WORDS:
        title = " ".join(words[:CITATION_KEPT_WORDS]).rstrip(",;:.") + "…"
    return f"{chunk['source_document']}{SECTION_SEPARATOR}{head}{separator}{title}"


def format_context(context: list[Mapping]) -> str:
    if not context:
        return NO_CONTEXT
    return "\n\n".join(f"[Fuente: {citation(chunk)}]\n{chunk['text']}" for chunk in context)


def build_messages(question: str, context: list[Mapping]) -> list[dict]:
    user = f"CONTEXTO:\n\n{format_context(context)}\n\nPREGUNTA DEL SDR:\n{question.strip()}"
    return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user}]


def generate_answer(question: str, context: list[dict]) -> str:
    """Respuesta de `GENERATION_MODEL`. Con el contexto vacío también se llama al modelo."""
    if not question.strip():
        raise ValueError("la pregunta está vacía")
    settings = ki.llm_settings()
    response = ki.llm_client(settings).chat.completions.create(
        model=settings.generation_model,
        messages=build_messages(question, context),
        temperature=GENERATION_TEMPERATURE,
        max_tokens=GENERATION_MAX_TOKENS,
        timeout=ki.llm_timeout(ki.GENERATION_TIMEOUT_SECONDS),
    )
    choice = response.choices[0] if response.choices else None
    answer = (choice.message.content or "").strip() if choice is not None else ""
    if not answer:
        raise GenerationError("el modelo devolvió una respuesta vacía")
    if choice.finish_reason == "length":
        raise GenerationError("la respuesta del modelo se cortó por longitud")
    return answer


# --- Consulta -------------------------------------------------------------------------------


def log_retrieval(question: str, chunks: list[Mapping]) -> None:
    """Chunks y scores en el log del servidor. Ni el texto de la pregunta ni el de los chunks."""
    logger.info(
        "knowledge query: %d caracteres, k=%d, min_score=%.3f, %d chunks recuperados",
        len(question), RAG_TOP_K, RAG_MIN_SCORE, len(chunks),
    )
    for rank, chunk in enumerate(chunks, start=1):
        logger.info(
            "  #%d score=%.4f %s (chunk_index=%s)",
            rank, chunk["score"], citation(chunk), chunk.get("chunk_index"),
        )


def query(question: str) -> str:
    """`retrieve()` + `generate_answer()`. Los errores se propagan; nunca devuelve un texto vacío."""
    chunks = retrieve(question)
    log_retrieval(question, chunks)
    return generate_answer(question, chunks)


# --- Clasificación de errores (para el 503 del endpoint) ------------------------------

FAILURE_REASONS = ("config", "rate_limited", "timeout", "unavailable", "generation")


def _is_timeout(error: BaseException) -> bool:
    """Un timeout de httpx (el de qdrant-client lo envuelve en `source`) o de la librería estándar."""
    seen: set[int] = set()
    pending: list[BaseException | None] = [error]
    while pending:
        current = pending.pop()
        if current is None or id(current) in seen:
            continue
        seen.add(id(current))
        names = {cls.__name__ for cls in type(current).__mro__}
        if isinstance(current, TimeoutError) or names & {"TimeoutException", "APITimeoutError"}:
            return True
        source = getattr(current, "source", None)
        pending += [current.__cause__, current.__context__, source if isinstance(source, BaseException) else None]
    return False


def failure_reason(error: BaseException) -> str:
    """Por qué falló una consulta, para elegir el mensaje del 503. Nunca mira el texto del error.

    - `config`: falta una variable o tiene un valor inválido.
    - `rate_limited`: el gateway respondió 429 (límite de frecuencia).
    - `timeout`: el proveedor o Qdrant no respondió a tiempo.
    - `generation`: el modelo devolvió una respuesta vacía o cortada.
    - `unavailable`: cualquier otro fallo del proveedor o de Qdrant (caído, 5xx, conexión rechazada).
    """
    from openai import RateLimitError  # noqa: PLC0415

    if isinstance(error, ki.KnowledgeConfigError):
        return "config"
    if isinstance(error, GenerationError):
        return "generation"
    if isinstance(error, RateLimitError):
        return "rate_limited"
    if _is_timeout(error):
        return "timeout"
    return "unavailable"


def configure_logger() -> None:
    """Un handler propio, con el aspecto de las líneas de uvicorn (como `core/timing.py`)."""
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(levelname)s:     %(name)s %(message)s"))
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False


configure_logger()


def main(questions: list[str]) -> int:
    if not questions:
        print("Uso: python knowledge_rag.py \"¿pregunta?\" [\"¿otra?\" …]", file=sys.stderr)
        return 2
    ki.use_batch_retries()
    for question in questions:
        print(f"\n### {question}\n", flush=True)
        try:
            print(query(question), flush=True)
        except ki.KnowledgeConfigError as error:
            print(f"Configuración: {error}", file=sys.stderr)
            return 2
        except Exception as error:  # noqa: BLE001 (resumen del fallo sin traza ni secretos)
            status = getattr(error, "status_code", None)
            detail = f" (HTTP {status})" if status else ""
            print(f"Error: {type(error).__name__}{detail}: {str(error)[:300]}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
