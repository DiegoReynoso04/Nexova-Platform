"""Indexación de la base de conocimiento de ventas en Qdrant (Hito 7, RAG).

`embed()` convierte un texto en vector con `EMBEDDING_MODEL`; `setup()` lee los
cuatro documentos de `docs/company-knowledge-base/`, los parte con
`data/process/knowledge_chunking.py`, calcula los embeddings y recrea la
colección `nexova_knowledge`. Diseño en `docs/rag/rag-design.md`; decisiones en
`docs/rag/analysis.md` §4 (B, C y F).

**Dónde corre.** `setup()`, en el host con el venv de `services/api` (el único
con `openai` y `qdrant-client`) y Qdrant en `127.0.0.1:6333`, desde
`services/api`:

    $env:QDRANT_URL = "http://127.0.0.1:6333"
    uv run --no-sync --env-file ../../.env python ../../data/pipelines/knowledge_index.py

`uv run --env-file` carga el `.env` de la raíz en el proceso sin imprimirlo; la
`QDRANT_URL` de la terminal gana a la del archivo. La API solo usa `embed()`
(para la consulta) y recibe este archivo como `/pipelines/knowledge_index.py`.

**Importaciones diferidas.** Los SDK se importan dentro de las funciones que
los usan, y `knowledge_chunking` dentro de `chunk_corpus()`: así el módulo se
importa sin ellos (la API no tiene `data/process`; el venv de `data/pipelines`
no tiene los SDK). Nunca se imprime ni se registra un valor del `.env`.
"""

from __future__ import annotations

import functools
import importlib
import importlib.util
import os
import sys
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

if TYPE_CHECKING:  # solo para los tipos: en tiempo de ejecución se importan dentro de las funciones
    from openai import OpenAI
    from qdrant_client import QdrantClient

COLLECTION = "nexova_knowledge"
COMPANY = "nexova"
LANGUAGE = "es"
# `source_document` (el valor del payload) → archivo de docs/company-knowledge-base/.
SOURCE_DOCUMENTS: dict[str, str] = {
    "service-lines": "nexova-service-lines.es.md",
    "pricing-model": "nexova-pricing-model.es.md",
    "hiring-process-sla": "nexova-hiring-process-sla.es.md",
    "objection-handling": "nexova-objection-handling.es.md",
}
# Espacio de nombres fijo de los IDs: `uuid5(POINT_ID_NAMESPACE, "<source_document>:<chunk_index>")`.
POINT_ID_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "nexova-platform/nexova_knowledge")

LLM_VARIABLES = ("LLM_BASE_URL", "LLM_API_KEY", "EMBEDDING_MODEL", "GENERATION_MODEL")
# Tiempos de espera (Fase 6; medición en docs/rag/analysis.md §7). El peor caso de una consulta
# queda acotado por la suma: embedding (2 + 4 s) + Qdrant (3 s) + generación (2 + 12 s) ≈ 23 s.
# Medido: embedding con mediana 0,30 s y máximo 0,66 s; generación con máximo 2,2 s (gpt-6-luna).
LLM_CONNECT_TIMEOUT_SECONDS = 2.0
EMBEDDING_TIMEOUT_SECONDS = 4.0
GENERATION_TIMEOUT_SECONDS = 12.0
QDRANT_TIMEOUT_SECONDS = 3
# Sin reintentos en la consulta interactiva (la API): el gateway limita la frecuencia con un 429 y
# `Retry-After: 60`, y el SDK esperaría esos 60 s antes de reintentar. Mejor un 503 inmediato.
LLM_MAX_RETRIES = 0
# Los scripts por lotes (`setup()`, la eval, la prueba manual) sí esperan: ver `use_batch_retries()`.
BATCH_MAX_RETRIES = 2


class KnowledgeConfigError(RuntimeError):
    """Falta configuración o es incoherente. El mensaje nombra variables, nunca valores."""


class IndexingError(RuntimeError):
    """El proveedor o Qdrant devolvieron algo inutilizable (vector vacío, conteo distinto…)."""


@dataclass(frozen=True)
class LlmSettings:
    base_url: str
    api_key: str = field(repr=False)
    embedding_model: str
    generation_model: str


@dataclass(frozen=True)
class SetupReport:
    chunks_per_document: dict[str, int]
    dimension: int

    @property
    def total(self) -> int:
        return sum(self.chunks_per_document.values())


# --- Configuración ---------------------------------------------------------------


def _required(environ: Mapping[str, str], names: tuple[str, ...]) -> dict[str, str]:
    values = {name: environ.get(name, "").strip() for name in names}
    missing = [name for name, value in values.items() if not value]
    if missing:
        raise KnowledgeConfigError(f"faltan variables de entorno: {', '.join(missing)}")
    return values


def llm_settings(environ: Mapping[str, str] | None = None) -> LlmSettings:
    """Las cuatro variables del LLM. Falla si falta alguna o si los dos modelos coinciden."""
    values = _required(os.environ if environ is None else environ, LLM_VARIABLES)
    if values["EMBEDDING_MODEL"] == values["GENERATION_MODEL"]:
        raise KnowledgeConfigError("EMBEDDING_MODEL y GENERATION_MODEL no pueden ser el mismo modelo")
    return LlmSettings(
        base_url=values["LLM_BASE_URL"],
        api_key=values["LLM_API_KEY"],
        embedding_model=values["EMBEDDING_MODEL"],
        generation_model=values["GENERATION_MODEL"],
    )


def qdrant_url(environ: Mapping[str, str] | None = None) -> str:
    return _required(os.environ if environ is None else environ, ("QDRANT_URL",))["QDRANT_URL"]


# --- Clientes ----------------------------------------------------------------------


def llm_timeout(read_seconds: float):
    """`openai.Timeout` (el de httpx): conexión corta y lectura según la llamada."""
    from openai import Timeout  # noqa: PLC0415

    return Timeout(read_seconds, connect=LLM_CONNECT_TIMEOUT_SECONDS)


@functools.cache
def llm_client(settings: LlmSettings) -> OpenAI:
    """Cliente del endpoint compatible con OpenAI (uno por configuración).

    Cada llamada fija su propio tiempo de lectura (`embed()` y `generate_answer()`); este es el
    de reserva. Los reintentos son los de `LLM_MAX_RETRIES` cuando se crea el cliente.
    """
    from openai import OpenAI  # noqa: PLC0415 (importación diferida: ver el docstring del módulo)

    return OpenAI(
        base_url=settings.base_url,
        api_key=settings.api_key,
        timeout=llm_timeout(GENERATION_TIMEOUT_SECONDS),
        max_retries=LLM_MAX_RETRIES,
    )


def use_batch_retries() -> None:
    """Para los scripts por lotes: reintentan y respetan el `Retry-After` del gateway (hasta 60 s).

    Se llama al principio de su `main()`, antes de la primera llamada al proveedor. La API no la
    llama nunca: una consulta interactiva falla rápido (503) en lugar de esperar un minuto.
    """
    global LLM_MAX_RETRIES
    LLM_MAX_RETRIES = BATCH_MAX_RETRIES
    llm_client.cache_clear()


@functools.cache
def qdrant_client(url: str) -> QdrantClient:
    from qdrant_client import QdrantClient  # noqa: PLC0415

    return QdrantClient(url=url, timeout=QDRANT_TIMEOUT_SECONDS)


# --- Embeddings --------------------------------------------------------------------


def embed(text: str) -> list[float]:
    """Vector de `text` con `EMBEDDING_MODEL`. Los errores del proveedor se propagan."""
    if not text.strip():
        raise ValueError("no se puede calcular el embedding de un texto vacío")
    settings = llm_settings()
    response = llm_client(settings).embeddings.create(
        model=settings.embedding_model, input=text, timeout=llm_timeout(EMBEDDING_TIMEOUT_SECONDS)
    )
    vector = list(response.data[0].embedding) if response.data else []
    if not vector:
        raise IndexingError("el proveedor devolvió un embedding vacío")
    return vector


def embedding_input(section: str, text: str) -> str:
    """Lo que se vectoriza: la ruta de títulos da el tema («Modelo de Tarifas › …») al texto literal."""
    return f"{section}\n\n{text}"


# --- Corpus y chunks -----------------------------------------------------------------


def corpus_dir() -> Path:
    """`docs/company-knowledge-base/` del monorepo (no existe dentro de la imagen de la API)."""
    parents = Path(__file__).resolve().parents
    directory = parents[2] / "docs" / "company-knowledge-base" if len(parents) > 2 else None
    if directory is None or not directory.is_dir():
        raise KnowledgeConfigError("no se encuentra docs/company-knowledge-base (setup() corre en el host)")
    return directory


def read_corpus(directory: Path) -> dict[str, str]:
    """Texto de los cuatro documentos, por `source_document`. Falla si falta alguno."""
    missing = [file for file in SOURCE_DOCUMENTS.values() if not (directory / file).is_file()]
    if missing:
        raise KnowledgeConfigError(f"faltan documentos del corpus: {', '.join(missing)}")
    return {name: (directory / file).read_text(encoding="utf-8") for name, file in SOURCE_DOCUMENTS.items()}


def _chunking_module():
    """`knowledge_chunking` (data/process); desde el host se añade su carpeta a `sys.path`."""
    if importlib.util.find_spec("knowledge_chunking") is None:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "process"))
    return importlib.import_module("knowledge_chunking")


def chunk_corpus(documents: Mapping[str, str]) -> dict[str, list]:
    """Chunks de cada documento, en el orden de `SOURCE_DOCUMENTS`."""
    chunk_markdown = _chunking_module().chunk_markdown
    return {name: chunk_markdown(documents[name]) for name in SOURCE_DOCUMENTS}


def point_id(source_document: str, chunk_index: int) -> str:
    """ID determinista: dos ejecuciones de `setup()` escriben los mismos puntos."""
    return str(uuid.uuid5(POINT_ID_NAMESPACE, f"{source_document}:{chunk_index}"))


def payload(source_document: str, chunk) -> dict:
    return {
        "company": COMPANY,
        "source_document": source_document,
        "section": chunk.section,
        "language": LANGUAGE,
        "chunk_index": chunk.chunk_index,
        "text": chunk.text,
    }


def embed_chunks(chunks: Mapping[str, list], embed_fn: Callable[[str], list[float]]) -> dict[str, list[list[float]]]:
    """Un embedding real por chunk, antes de tocar Qdrant: si el proveedor falla, la colección no cambia."""
    return {name: [embed_fn(embedding_input(c.section, c.text)) for c in items] for name, items in chunks.items()}


def vector_dimension(vectors: Mapping[str, list[list[float]]]) -> int:
    """La dimensión sale de los vectores reales; todos deben medir lo mismo."""
    sizes = {len(vector) for items in vectors.values() for vector in items}
    if len(sizes) != 1 or 0 in sizes:
        raise IndexingError(f"el proveedor devolvió vectores de dimensiones distintas: {sorted(sizes)}")
    return sizes.pop()


def build_points(chunks: Mapping[str, list], vectors: Mapping[str, list[list[float]]]) -> list:
    from qdrant_client import models  # noqa: PLC0415

    return [
        models.PointStruct(id=point_id(name, chunk.chunk_index), vector=vector, payload=payload(name, chunk))
        for name in chunks
        for chunk, vector in zip(chunks[name], vectors[name], strict=True)
    ]


# --- Qdrant ----------------------------------------------------------------------------


def recreate_collection(client: QdrantClient, dimension: int) -> None:
    """Borra y crea la colección (coseno): no queda ningún punto de un chunking anterior."""
    from qdrant_client import models  # noqa: PLC0415

    if client.collection_exists(COLLECTION):
        client.delete_collection(COLLECTION)
    client.create_collection(
        COLLECTION,
        vectors_config=models.VectorParams(size=dimension, distance=models.Distance.COSINE),
    )


def store_points(client: QdrantClient, points: list) -> None:
    """Escribe los puntos y comprueba que Qdrant guarda exactamente esos."""
    client.upsert(COLLECTION, points=points, wait=True)
    stored = client.count(COLLECTION, exact=True).count
    if stored != len(points):
        raise IndexingError(f"Qdrant guarda {stored} puntos y se escribieron {len(points)}")


def setup(
    *,
    client: QdrantClient | None = None,
    embed_fn: Callable[[str], list[float]] = embed,
    documents: Mapping[str, str] | None = None,
) -> SetupReport:
    """Recrea `nexova_knowledge` desde el corpus. Idempotente: mismos chunks, mismos IDs, mismo conteo.

    Los parámetros solo existen para los tests (sin red); en uso normal se llama `setup()`.
    """
    if client is None:
        llm_settings()  # falla antes de leer nada si falta configuración
        client = qdrant_client(qdrant_url())
    chunks = chunk_corpus(read_corpus(corpus_dir()) if documents is None else documents)
    vectors = embed_chunks(chunks, embed_fn)
    dimension = vector_dimension(vectors)
    points = build_points(chunks, vectors)
    recreate_collection(client, dimension)
    store_points(client, points)
    return SetupReport({name: len(items) for name, items in chunks.items()}, dimension)


def main() -> int:
    use_batch_retries()
    try:
        report = setup()
    except KnowledgeConfigError as error:
        print(f"Configuración: {error}", file=sys.stderr)
        return 2
    except Exception as error:  # noqa: BLE001 (el script resume el fallo sin traza ni secretos)
        status = getattr(error, "status_code", None)
        detail = f" (HTTP {status})" if status else ""
        print(f"Error al indexar: {type(error).__name__}{detail}: {str(error)[:300]}", file=sys.stderr)
        return 1
    target = urlsplit(qdrant_url())
    print(f"Colección {COLLECTION} recreada en {target.hostname}:{target.port} (coseno, dimensión {report.dimension})")
    for name, count in report.chunks_per_document.items():
        print(f"  {name}: {count} chunks")
    print(f"Total: {report.total} chunks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
