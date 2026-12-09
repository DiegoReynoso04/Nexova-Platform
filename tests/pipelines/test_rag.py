"""RAG de la base de conocimiento (Hito 7): indexación (`data/pipelines/knowledge_index.py`) y
consulta (`data/pipelines/knowledge_rag.py`).

Sin red, sin Qdrant y sin LLM: el cliente de Qdrant, `embed` y el cliente del LLM se sustituyen por dobles. Corre con el
venv de `services/api` (el único con `openai` y `qdrant-client`), desde la raíz:

    services\\api\\.venv\\Scripts\\python -m pytest tests/pipelines/test_rag.py

El chunking puro tiene sus tests en `data/process/tests/test_knowledge_chunking.py` (unittest).
"""

import ast
import hashlib
import logging
import uuid
from pathlib import Path
from types import SimpleNamespace

import knowledge_chunking
import knowledge_index as ki
import knowledge_rag as rag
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


# === Consulta (`data/pipelines/knowledge_rag.py`) ==========================================

PRICING = {"company": "nexova", "source_document": "pricing-model", "section": "Modelo de Tarifas › Formación corporativa",
           "language": "es", "chunk_index": 2, "text": "- Programa de 8 semanas: desde 6.200 USD para grupos de hasta 15 personas."}
TERNA = {"company": "nexova", "source_document": "objection-handling",
         "section": "Manejo de Objeciones Comunes de Prospectos › ¿Qué pasa si no estoy conforme con la terna presentada?",
         "language": "es", "chunk_index": 2, "text": "Respuesta: una ronda adicional de búsqueda sin costo."}


class FakeSearch:
    """`query_points` de qdrant-client: devuelve los puntos dados y registra la llamada."""

    def __init__(self, scored: list[tuple[dict, float]]):
        self.scored = scored
        self.calls: list[dict] = []

    def query_points(self, collection_name, **kwargs):
        self.calls.append({"collection_name": collection_name, **kwargs})
        return SimpleNamespace(points=[SimpleNamespace(payload=dict(p), score=s) for p, s in self.scored])


@pytest.fixture
def search(monkeypatch):
    """Sustituye embed y Qdrant; devuelve una función que fija los resultados."""
    embedded: list[str] = []

    def install(scored):
        client = FakeSearch(scored)
        monkeypatch.setattr(ki, "embed", lambda text: embedded.append(text) or [0.1] * DIMENSION)
        monkeypatch.setattr(ki, "qdrant_url", lambda environ=None: "http://qdrant.invalid")
        monkeypatch.setattr(ki, "qdrant_client", lambda url: client)
        client.embedded = embedded
        return client

    return install


class FakeChat:
    """`chat.completions.create` con la respuesta fijada y registro de los argumentos."""

    def __init__(self, content="Respuesta de vendedor.\n\nFuentes:\n- pricing-model › …", finish_reason="stop", choices=True):
        self.calls: list[dict] = []
        self.content, self.finish_reason, self.choices = content, finish_reason, choices
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if not self.choices:
            return SimpleNamespace(choices=[])
        message = SimpleNamespace(content=self.content)
        return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason=self.finish_reason)])


@pytest.fixture
def chat(llm_env, monkeypatch):
    def install(**kwargs):
        client = FakeChat(**kwargs)
        monkeypatch.setattr(ki, "llm_client", lambda settings: client)
        return client

    return install


# --- retrieve() ---------------------------------------------------------------------------


def test_retrieve_drops_scores_below_min_score_and_returns_dicts(search):
    search([(PRICING, 0.66), (TERNA, 0.20)])
    chunks = rag.retrieve("¿cuánto cuesta?", k=5, min_score=0.3)
    assert chunks == [{**PRICING, "score": 0.66}]
    assert all(type(chunk) is dict for chunk in chunks)


def test_retrieve_can_return_fewer_than_k_or_none(search):
    search([(PRICING, 0.66)])
    assert len(rag.retrieve("pregunta", k=5, min_score=0.0)) == 1
    search([(PRICING, 0.10)])
    assert rag.retrieve("pregunta", k=5, min_score=0.5) == []


def test_retrieve_embeds_once_and_asks_qdrant_for_k_with_the_threshold(search):
    client = search([(TERNA, 0.63), (PRICING, 0.66)])
    chunks = rag.retrieve("¿y la terna?", k=3, min_score=0.25)
    assert client.embedded == ["¿y la terna?"]
    assert len(client.calls) == 1
    call = client.calls[0]
    assert call["collection_name"] == "nexova_knowledge"
    assert (call["limit"], call["score_threshold"], call["with_payload"]) == (3, 0.25, True)
    assert call["query_filter"].must[0].key == "company" and call["query_filter"].must[0].match.value == "nexova"
    assert [chunk["score"] for chunk in chunks] == [0.66, 0.63]  # de mayor a menor
    assert {"source_document", "section", "text"} <= set(chunks[0])


def test_retrieve_rejects_k_below_one(search):
    search([])
    with pytest.raises(ValueError):
        rag.retrieve("pregunta", k=0)


def test_retrieve_propagates_qdrant_errors(monkeypatch):
    class QdrantDown(Exception):
        pass

    def failing(collection_name, **kwargs):
        raise QdrantDown("connection refused")

    monkeypatch.setattr(ki, "embed", lambda text: [0.1])
    monkeypatch.setattr(ki, "qdrant_url", lambda environ=None: "http://qdrant.invalid")
    monkeypatch.setattr(ki, "qdrant_client", lambda url: SimpleNamespace(query_points=failing))
    with pytest.raises(QdrantDown):
        rag.retrieve("pregunta")


# --- Configuración de la consulta ------------------------------------------------------------


def test_top_k_and_min_score_defaults_and_validation():
    assert rag.top_k_from({}) == 5 and rag.min_score_from({}) == 0.0
    assert rag.top_k_from({"RAG_TOP_K": "3"}) == 3 and rag.min_score_from({"RAG_MIN_SCORE": "0.3"}) == 0.3
    for environ in ({"RAG_TOP_K": "0"}, {"RAG_TOP_K": "tres"}):
        with pytest.raises(ki.KnowledgeConfigError):
            rag.top_k_from(environ)
    for environ in ({"RAG_MIN_SCORE": "1.5"}, {"RAG_MIN_SCORE": "alto"}):
        with pytest.raises(ki.KnowledgeConfigError):
            rag.min_score_from(environ)


# --- Citas -------------------------------------------------------------------------------------


def test_the_separator_matches_the_chunker():
    assert rag.SECTION_SEPARATOR == knowledge_chunking.SECTION_SEPARATOR


def test_citation_shortens_only_the_two_long_sla_titles():
    documents = ki.read_corpus(ki.corpus_dir())
    citations = {chunk.section: rag.citation({"source_document": name, "section": chunk.section})
                 for name, chunks in ki.chunk_corpus(documents).items() for chunk in chunks}
    shortened = {section: cited for section, cited in citations.items() if cited.endswith("…")}
    assert sorted(shortened.values()) == [
        "hiring-process-sla › SLA del Proceso de Contratación › Nexova no garantiza tiempos de entrega para búsquedas…",
        "hiring-process-sla › SLA del Proceso de Contratación › Si a las 4 semanas de una búsqueda…",
    ]
    for section, cited in citations.items():
        if section not in shortened:
            assert cited.endswith(section)  # el resto, con la section completa


# --- generate_answer() ----------------------------------------------------------------------------


def test_generate_answer_uses_the_generation_model_with_low_fixed_temperature(chat):
    client = chat()
    rag.generate_answer("¿cuánto cuesta?", [{**PRICING, "score": 0.66}])
    call = client.calls[0]
    assert call["model"] == "modelo-generacion" and call["model"] != ENV["EMBEDDING_MODEL"]
    assert call["temperature"] == rag.GENERATION_TEMPERATURE <= 0.2


def test_the_prompt_carries_the_chunk_text_its_citation_and_the_business_rules(chat):
    client = chat()
    rag.generate_answer("¿cuánto cuesta?", [{**PRICING, "score": 0.66}])
    system, user = client.calls[0]["messages"]
    assert system["role"] == "system" and user["role"] == "user"
    for rule in ("22 %", "aprobación", "promedios", "reemplazo de 6 meses", "competencia", "Fuentes:",
                 "no tiene información suficiente", "No copies", "texto plano",
                 # Cifras de casos distintos (p. ej. plazos por perfil frente al «6 a 8 semanas» de una línea):
                 "di a qué caso corresponde cada cifra",
                 "no combines cifras de fragmentos distintos en una sola"):
        assert rule in system["content"], rule
    assert PRICING["text"] in user["content"]
    assert "[Fuente: pricing-model › Modelo de Tarifas › Formación corporativa]" in user["content"]
    assert "¿cuánto cuesta?" in user["content"]


def test_with_empty_context_the_model_is_still_called_in_no_information_mode(chat):
    client = chat(content="La base de conocimiento no tiene información suficiente sobre eso.\n\nFuentes: ninguna")
    answer = rag.generate_answer("¿qué tiempo hará?", [])
    assert len(client.calls) == 1
    assert rag.NO_CONTEXT in client.calls[0]["messages"][1]["content"]
    assert answer.startswith("La base de conocimiento no tiene información suficiente")


@pytest.mark.parametrize("kwargs", [{"content": ""}, {"content": "   "}, {"content": None}, {"choices": False}])
def test_an_empty_model_answer_is_an_error_never_an_empty_string(chat, kwargs):
    chat(**kwargs)
    with pytest.raises(rag.GenerationError):
        rag.generate_answer("pregunta", [])


def test_a_truncated_model_answer_is_an_error(chat):
    chat(finish_reason="length")
    with pytest.raises(rag.GenerationError):
        rag.generate_answer("pregunta", [])


def test_generate_answer_rejects_an_empty_question_without_calling_the_model(chat):
    client = chat()
    with pytest.raises(ValueError):
        rag.generate_answer("  ", [])
    assert client.calls == []


# --- query() ---------------------------------------------------------------------------------------


class CapturedLogs(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lines: list[str] = []

    def emit(self, record):
        self.lines.append(record.getMessage())


@pytest.fixture
def knowledge_logs():
    handler = CapturedLogs()
    rag.logger.addHandler(handler)
    yield handler.lines
    rag.logger.removeHandler(handler)


def test_query_is_retrieve_then_generate_and_returns_exactly_the_model_output(monkeypatch, knowledge_logs):
    calls = []
    chunks = [{**PRICING, "score": 0.6675}]
    monkeypatch.setattr(rag, "retrieve", lambda question: calls.append(("retrieve", question)) or chunks)
    monkeypatch.setattr(rag, "generate_answer",
                        lambda question, context: calls.append(("generate", question, context)) or "Respuesta del modelo.")
    assert rag.query("¿cuánto cuesta?") == "Respuesta del modelo."
    assert calls == [("retrieve", "¿cuánto cuesta?"), ("generate", "¿cuánto cuesta?", chunks)]


def test_query_never_returns_raw_chunk_text(search, chat):
    search([(PRICING, 0.66)])
    chat(content="Desde 6.200 USD para hasta 15 personas.\n\nFuentes:\n- pricing-model › Modelo de Tarifas › Formación corporativa")
    answer = rag.query("¿cuánto cuesta un programa de 8 semanas?")
    assert PRICING["text"] not in answer
    assert answer.startswith("Desde 6.200 USD")


def test_query_with_nothing_retrieved_still_asks_the_model(search, chat):
    search([])
    client = chat(content="La base de conocimiento no tiene información suficiente.\n\nFuentes: ninguna")
    rag.query("¿qué tiempo hará mañana?")
    assert len(client.calls) == 1 and rag.NO_CONTEXT in client.calls[0]["messages"][1]["content"]


def test_query_propagates_provider_errors(search, monkeypatch, llm_env):
    class ProviderDown(Exception):
        pass

    def create(**kwargs):
        raise ProviderDown("modelo retirado")

    search([(PRICING, 0.66)])
    monkeypatch.setattr(ki, "llm_client", lambda settings: SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create))))
    with pytest.raises(ProviderDown):
        rag.query("¿cuánto cuesta?")


def test_query_logs_sources_and_scores_but_not_the_texts(search, chat, knowledge_logs):
    search([(PRICING, 0.6675), (TERNA, 0.2017)])
    chat()
    question = "¿cuánto cuesta un programa de 8 semanas para mi empresa?"
    rag.query(question)
    log = "\n".join(knowledge_logs)
    assert "2 chunks recuperados" in log
    assert "score=0.6675 pricing-model › Modelo de Tarifas › Formación corporativa" in log
    assert "score=0.2017" in log
    assert question not in log and PRICING["text"] not in log and TERNA["text"] not in log
