"""RAG de la base de conocimiento (Hito 7): indexación (`data/pipelines/knowledge_index.py`).

Sin red, sin Qdrant y sin LLM: el cliente de Qdrant y `embed` se sustituyen por dobles. Corre con el
venv de `services/api` (el único con `openai` y `qdrant-client`), desde la raíz:

    services\\api\\.venv\\Scripts\\python -m pytest tests/pipelines/test_rag.py

El chunking puro tiene sus tests en `data/process/tests/test_knowledge_chunking.py` (unittest).
"""

import ast
import hashlib
import uuid
from pathlib import Path
from types import SimpleNamespace

import knowledge_index as ki
import pytest
from qdrant_client import models

SECRET = "valor-secreto-de-prueba"
ENV = {
    "LLM_BASE_URL": "http://llm.invalid",
    "LLM_API_KEY": SECRET,
    "EMBEDDING_MODEL": "modelo-embeddings",
    "GENERATION_MODEL": "modelo-generacion",
}
DIMENSION = 8


def fake_embed(text: str) -> list[float]:
    """Vector determinista por texto (sin red)."""
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    return [byte / 255 for byte in digest[:DIMENSION]]


class FakeQdrant:
    """Lo que `setup()` usa del cliente de Qdrant, con registro de llamadas."""

    def __init__(self, *, exists: bool = False, count_offset: int = 0):
        self.exists = exists
        self.count_offset = count_offset
        self.calls: list[tuple] = []
        self.points: list[models.PointStruct] = []

    def collection_exists(self, name):
        self.calls.append(("exists", name))
        return self.exists

    def delete_collection(self, name):
        self.calls.append(("delete", name))
        self.exists = False
        self.points = []

    def create_collection(self, name, vectors_config):
        self.calls.append(("create", name, vectors_config.size, vectors_config.distance))
        self.exists = True

    def upsert(self, name, points, wait):
        self.calls.append(("upsert", name, len(points), wait))
        self.points = list(points)

    def count(self, name, exact):
        assert exact
        return SimpleNamespace(count=len(self.points) + self.count_offset)


@pytest.fixture
def llm_env(monkeypatch):
    for name, value in ENV.items():
        monkeypatch.setenv(name, value)


def fake_llm(create):
    return lambda settings: SimpleNamespace(embeddings=SimpleNamespace(create=create))


# --- Configuración ----------------------------------------------------------------


def test_llm_settings_names_every_missing_variable_and_no_value():
    environ = {**ENV, "LLM_BASE_URL": "  ", "GENERATION_MODEL": ""}
    with pytest.raises(ki.KnowledgeConfigError) as error:
        ki.llm_settings(environ)
    assert "LLM_BASE_URL" in str(error.value) and "GENERATION_MODEL" in str(error.value)
    assert SECRET not in str(error.value)


def test_llm_settings_rejects_the_same_model_for_embeddings_and_generation():
    with pytest.raises(ki.KnowledgeConfigError, match="EMBEDDING_MODEL y GENERATION_MODEL"):
        ki.llm_settings({**ENV, "GENERATION_MODEL": ENV["EMBEDDING_MODEL"]})


def test_settings_repr_hides_the_api_key():
    assert SECRET not in repr(ki.llm_settings(ENV))


def test_qdrant_url_is_required():
    with pytest.raises(ki.KnowledgeConfigError, match="QDRANT_URL"):
        ki.qdrant_url({})


# --- embed() ------------------------------------------------------------------------


def test_embed_fails_before_calling_the_provider_when_both_models_are_equal(llm_env, monkeypatch):
    monkeypatch.setenv("GENERATION_MODEL", ENV["EMBEDDING_MODEL"])
    monkeypatch.setattr(ki, "llm_client", lambda settings: pytest.fail("no debe llamar al proveedor"))
    with pytest.raises(ki.KnowledgeConfigError):
        ki.embed("hola")


def test_embed_uses_the_embedding_model_and_returns_a_list(llm_env, monkeypatch):
    calls = []

    def create(model, input):
        calls.append((model, input))
        return SimpleNamespace(data=[SimpleNamespace(embedding=(0.1, 0.2, 0.3))])

    monkeypatch.setattr(ki, "llm_client", fake_llm(create))
    assert ki.embed("¿cuánto cuesta?") == [0.1, 0.2, 0.3]
    assert calls == [("modelo-embeddings", "¿cuánto cuesta?")]


@pytest.mark.parametrize("data", [[], [SimpleNamespace(embedding=[])]])
def test_embed_rejects_an_empty_vector(llm_env, monkeypatch, data):
    monkeypatch.setattr(ki, "llm_client", fake_llm(lambda model, input: SimpleNamespace(data=data)))
    with pytest.raises(ki.IndexingError):
        ki.embed("texto")


def test_embed_rejects_empty_text_without_calling_the_provider(llm_env, monkeypatch):
    monkeypatch.setattr(ki, "llm_client", lambda settings: pytest.fail("no debe llamar al proveedor"))
    with pytest.raises(ValueError):
        ki.embed("   ")


def test_embed_propagates_provider_errors(llm_env, monkeypatch):
    class ProviderDown(Exception):
        pass

    def create(model, input):
        raise ProviderDown("modelo retirado")

    monkeypatch.setattr(ki, "llm_client", fake_llm(create))
    with pytest.raises(ProviderDown):
        ki.embed("texto")


# --- IDs, payload y dimensión -----------------------------------------------------------


def test_point_ids_are_uuid5_of_document_and_index():
    first = ki.point_id("pricing-model", 0)
    assert first == ki.point_id("pricing-model", 0)
    assert uuid.UUID(first).version == 5
    assert len({ki.point_id(doc, i) for doc in ki.SOURCE_DOCUMENTS for i in range(5)}) == 4 * 5


def test_payload_has_exactly_the_briefing_fields():
    chunk = SimpleNamespace(chunk_index=2, section="Modelo de Tarifas › Formación corporativa", text="…")
    assert ki.payload("pricing-model", chunk) == {
        "company": "nexova",
        "source_document": "pricing-model",
        "section": "Modelo de Tarifas › Formación corporativa",
        "language": "es",
        "chunk_index": 2,
        "text": "…",
    }


def test_vector_dimension_requires_one_size():
    assert ki.vector_dimension({"a": [[0.0] * 3, [1.0] * 3]}) == 3
    with pytest.raises(ki.IndexingError):
        ki.vector_dimension({"a": [[0.0] * 3], "b": [[0.0] * 4]})


def test_embedding_input_puts_the_section_before_the_text():
    assert ki.embedding_input("Doc › Parte", "Texto.") == "Doc › Parte\n\nTexto."


# --- setup() -----------------------------------------------------------------------------


def test_setup_indexes_the_real_corpus_with_the_expected_counts():
    client = FakeQdrant()
    report = ki.setup(client=client, embed_fn=fake_embed)
    assert report.chunks_per_document == {
        "service-lines": 3, "pricing-model": 3, "hiring-process-sla": 3, "objection-handling": 4}
    assert report.total == 13 and report.dimension == DIMENSION
    assert all(count >= 3 for count in report.chunks_per_document.values())
    assert ("create", "nexova_knowledge", DIMENSION, models.Distance.COSINE) in client.calls
    assert ("upsert", "nexova_knowledge", 13, True) in client.calls
    assert {point.payload["source_document"] for point in client.points} == set(ki.SOURCE_DOCUMENTS)


def test_setup_twice_writes_the_same_points():
    client = FakeQdrant()
    ki.setup(client=client, embed_fn=fake_embed)
    first = [(point.id, point.payload) for point in client.points]
    ki.setup(client=client, embed_fn=fake_embed)
    assert [(point.id, point.payload) for point in client.points] == first
    assert client.calls.count(("delete", "nexova_knowledge")) == 1  # la segunda vez la colección ya existía


def test_setup_takes_the_dimension_from_the_real_vectors():
    client = FakeQdrant()
    report = ki.setup(client=client, embed_fn=lambda text: [0.5] * 1024)
    assert report.dimension == 1024
    assert ("create", "nexova_knowledge", 1024, models.Distance.COSINE) in client.calls


def test_setup_leaves_the_collection_untouched_if_the_provider_fails():
    client = FakeQdrant(exists=True)

    def failing_embed(text):
        raise RuntimeError("proveedor caído")

    with pytest.raises(RuntimeError):
        ki.setup(client=client, embed_fn=failing_embed)
    assert client.calls == []


def test_setup_fails_if_qdrant_stores_a_different_count():
    with pytest.raises(ki.IndexingError):
        ki.setup(client=FakeQdrant(count_offset=1), embed_fn=fake_embed)


def test_main_reports_missing_configuration_without_values(monkeypatch, capsys):
    monkeypatch.setenv("LLM_API_KEY", SECRET)
    for name in ("LLM_BASE_URL", "EMBEDDING_MODEL", "GENERATION_MODEL", "QDRANT_URL"):
        monkeypatch.delenv(name, raising=False)
    assert ki.main() == 2
    output = capsys.readouterr()
    assert "LLM_BASE_URL" in output.err
    assert SECRET not in output.err + output.out


def test_the_sdks_are_imported_lazily():
    """Sin `openai` ni `qdrant_client` a nivel de módulo (salvo para los tipos): la API no tiene
    `data/process` y el venv de `data/pipelines` no tiene los SDK."""
    tree = ast.parse(Path(ki.__file__).read_text(encoding="utf-8"))
    top_level = {
        (node.module if isinstance(node, ast.ImportFrom) else alias.name).split(".")[0]
        for node in tree.body
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in node.names
    }
    assert not {"openai", "qdrant_client", "knowledge_chunking"} & top_level
