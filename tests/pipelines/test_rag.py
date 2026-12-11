"""RAG de la base de conocimiento (Hito 7): indexación (`data/pipelines/knowledge_index.py`),
consulta (`data/pipelines/knowledge_rag.py`) y evaluación (`data/pipelines/knowledge_eval.py`).

Sin red, sin Qdrant y sin LLM: el cliente de Qdrant, `embed` y el cliente del LLM se sustituyen por dobles. Corre con el
venv de `services/api` (el único con `openai` y `qdrant-client`), desde la raíz:

    services\\api\\.venv\\Scripts\\python -m pytest tests/pipelines/test_rag.py

El chunking puro tiene sus tests en `data/process/tests/test_knowledge_chunking.py` (unittest).
"""

import ast
import hashlib
import json
import logging
import uuid
from pathlib import Path
from types import SimpleNamespace

import knowledge_chunking
import knowledge_eval as ev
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

    def create(model, input, timeout):
        calls.append((model, input, timeout.read, timeout.connect))
        return SimpleNamespace(data=[SimpleNamespace(embedding=(0.1, 0.2, 0.3))])

    monkeypatch.setattr(ki, "llm_client", fake_llm(create))
    assert ki.embed("¿cuánto cuesta?") == [0.1, 0.2, 0.3]
    # Su propio tiempo de lectura, corto: el embedding tarda 0,3 s de mediana.
    assert calls == [("modelo-embeddings", "¿cuánto cuesta?", ki.EMBEDDING_TIMEOUT_SECONDS, ki.LLM_CONNECT_TIMEOUT_SECONDS)]


@pytest.mark.parametrize("data", [[], [SimpleNamespace(embedding=[])]])
def test_embed_rejects_an_empty_vector(llm_env, monkeypatch, data):
    monkeypatch.setattr(ki, "llm_client", fake_llm(lambda model, input, timeout: SimpleNamespace(data=data)))
    with pytest.raises(ki.IndexingError):
        ki.embed("texto")


def test_embed_rejects_empty_text_without_calling_the_provider(llm_env, monkeypatch):
    monkeypatch.setattr(ki, "llm_client", lambda settings: pytest.fail("no debe llamar al proveedor"))
    with pytest.raises(ValueError):
        ki.embed("   ")


def test_embed_propagates_provider_errors(llm_env, monkeypatch):
    class ProviderDown(Exception):
        pass

    def create(model, input, timeout):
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
    assert rag.top_k_from({}) == 5 and rag.min_score_from({}) == 0.25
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
    assert (call["timeout"].read, call["timeout"].connect) == (ki.GENERATION_TIMEOUT_SECONDS, ki.LLM_CONNECT_TIMEOUT_SECONDS)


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
    search([(PRICING, 0.6675), (TERNA, 0.3128)])
    chat()
    question = "¿cuánto cuesta un programa de 8 semanas para mi empresa?"
    rag.query(question)
    log = "\n".join(knowledge_logs)
    assert "2 chunks recuperados" in log
    assert "score=0.6675 pricing-model › Modelo de Tarifas › Formación corporativa" in log
    assert "score=0.3128" in log
    assert question not in log and PRICING["text"] not in log and TERNA["text"] not in log


# --- Evaluación (Fase 5): datos, Recall@3, umbral y comportamiento --------------------------

OBJECTION_TITLES = {
    chunk.section for chunk in knowledge_chunking.chunk_markdown(
        (ki.corpus_dir() / ki.SOURCE_DOCUMENTS["objection-handling"]).read_text(encoding="utf-8"))
} if ki.corpus_dir().is_dir() else set()


def real_sections() -> set[tuple[str, str]]:
    chunks = ki.chunk_corpus(ki.read_corpus(ki.corpus_dir()))
    return {(name, chunk.section) for name, items in chunks.items() for chunk in items}


def test_test_queries_cover_the_four_documents_and_real_objections():
    queries = ev.validate_test_queries(ev.load_json(ev.TEST_QUERIES))
    assert len(queries) >= 8
    assert {q["expected_source_document"] for q in queries} == set(ki.SOURCE_DOCUMENTS)
    objections = [q for q in queries if q["expected_section"] in OBJECTION_TITLES]
    assert len(objections) >= 2
    sections = real_sections()
    for entry in queries:
        assert ev.expected_key(entry) in sections, entry["id"]
        for item in entry.get("useful_secondary", []):
            assert (item["source_document"], item["section"]) in sections, entry["id"]
    duration = [q for q in queries if q["question"] == "¿Cuánto tarda una búsqueda?"]
    assert [q["expected_source_document"] for q in duration] == ["hiring-process-sla"]


def test_calibration_has_five_near_domain_and_five_out_of_domain_questions():
    calibration = ev.load_json(ev.CALIBRATION_QUERIES)
    assert len(calibration["near_domain"]) >= 5 and len(calibration["out_of_domain"]) >= 5
    test_queries = ev.load_json(ev.TEST_QUERIES)
    groups = ev.question_groups(test_queries, calibration)
    ids = [entry["id"] for entries in groups.values() for entry in entries]
    questions = [entry["question"] for entries in groups.values() for entry in entries]
    assert len(set(ids)) == len(ids) and len(set(questions)) == len(questions)


@pytest.mark.parametrize("change, message", [
    (lambda q: q + [dict(q[0])], "repetidos"),
    (lambda q: [{**q[0], "expected_section": " "}] + q[1:], "expected_section"),
    (lambda q: [{**q[0], "expected_source_document": "otro"}] + q[1:], "desconocido"),
])
def test_validate_test_queries_rejects_bad_entries(change, message):
    queries = ev.load_json(ev.TEST_QUERIES)
    with pytest.raises(ValueError, match=message):
        ev.validate_test_queries(change(queries))


def test_recall_counts_the_expected_chunk_within_k():
    assert ev.recall([1, 3, None, 4], 3) == 0.5
    assert ev.recall([1, 3, None, 4], 1) == 0.25
    assert ev.recall([], 3) == 0.0


def chunk(source, section, score):
    return {"source_document": source, "section": section, "text": "…", "score": score}


EXPECTED = chunk("pricing-model", "Modelo de Tarifas › Formación corporativa", 0.35)
SECONDARY = chunk("service-lines", "Líneas de Servicio › Formación corporativa", 0.30)
NOISE = [chunk("hiring-process-sla", f"SLA › ruido {n}", 0.40 - n / 100) for n in range(1, 5)]
OOD = [chunk("objection-handling", "Objeciones › 22%", 0.19)]


class FakeRetrieve:
    """`retrieve()` con scores fijados por pregunta; respeta `k` y `min_score` y registra las llamadas."""

    def __init__(self, table):
        self.table, self.calls = table, []

    def __call__(self, question, *, k, min_score):
        self.calls.append((question, k, min_score))
        ranked = sorted(self.table[question], key=lambda c: c["score"], reverse=True)
        return [c for c in ranked if c["score"] >= min_score][:k]


def report_for(threshold, top_k=5, secondary=SECONDARY):
    entry = {"id": "q1", "question": "¿formación?", "expected_source_document": "pricing-model",
             "expected_section": EXPECTED["section"],
             "useful_secondary": [{"source_document": secondary["source_document"], "section": secondary["section"]}]}
    calibration = {"near_domain": [{"id": "n1", "question": "¿nóminas?"}],
                   "out_of_domain": [{"id": "o1", "question": "¿paella?"}]}
    fake = FakeRetrieve({"¿formación?": [EXPECTED, secondary, *NOISE], "¿nóminas?": [NOISE[0]], "¿paella?": OOD})
    scores, report = ev.retrieval_report([entry], calibration, retrieve_fn=fake, threshold=threshold, top_k=top_k)
    return fake, scores, report


def test_recall_is_measured_with_retrieve_k3_with_and_without_the_threshold():
    fake, scores, report = report_for(threshold=0.36)
    assert ("¿formación?", 3, ev.NO_THRESHOLD) in fake.calls and ("¿formación?", 3, 0.36) in fake.calls
    # El esperado (0.35) va quinto, tras cuatro chunks de ruido (0.39–0.36): fallo con y sin umbral.
    assert report["recall_at_3_without_threshold"] == report["recall_at_3_with_threshold"] == 0.0
    fake, scores, report = report_for(threshold=0.25)
    detail = report["detail"][0]
    assert detail["expected_rank"] == 5 and detail["expected_score"] == 0.35
    # Todos los scores de todos los chunks se guardan, por grupo.
    assert [c["score"] for c in scores["groups"]["in_domain"][0]["chunks"]] == [0.39, 0.38, 0.37, 0.36, 0.35, 0.3]
    assert set(scores["groups"]) == {"in_domain", "near_domain", "out_of_domain"}


def test_recall_hits_when_the_expected_chunk_is_in_the_top_three():
    table = {"¿formación?": [EXPECTED, SECONDARY, NOISE[3]], "¿nóminas?": [], "¿paella?": OOD}
    entry = {"id": "q1", "question": "¿formación?", "expected_source_document": "pricing-model",
             "expected_section": EXPECTED["section"]}
    calibration = {"near_domain": [{"id": "n1", "question": "¿nóminas?"}],
                   "out_of_domain": [{"id": "o1", "question": "¿paella?"}]}
    _, low = ev.retrieval_report([entry], calibration, retrieve_fn=FakeRetrieve(table), threshold=0.25, top_k=5)
    _, high = ev.retrieval_report([entry], calibration, retrieve_fn=FakeRetrieve(table), threshold=0.5, top_k=5)
    assert low["recall_at_3_without_threshold"] == low["recall_at_3_with_threshold"] == 1.0
    # Un umbral por encima del chunk esperado lo pierde aunque esté primero.
    assert high["recall_at_3_without_threshold"] == 1.0 and high["recall_at_3_with_threshold"] == 0.0


def test_a_useful_secondary_is_lost_below_the_threshold_or_beyond_top_k():
    _, _, kept = report_for(threshold=0.25, top_k=6)
    assert kept["useful_secondary_lost"] == []
    _, _, below = report_for(threshold=0.32, top_k=6)
    assert [lost["id"] for lost in below["useful_secondary_lost"]] == ["q1"]
    _, _, beyond = report_for(threshold=0.25, top_k=5)  # el secundario es el sexto
    assert beyond["useful_secondary_lost"][0]["rank"] == 6


def test_calibration_reports_the_margin_and_what_passes_the_threshold():
    _, _, report = report_for(threshold=0.25)
    calibration = report["calibration"]
    assert calibration["margin"] == {"out_of_domain_max_any_chunk": 0.19,
                                     "useful_min_expected_or_secondary": 0.3, "gap": 0.11}
    assert calibration["out_of_domain"]["questions_with_context_at_threshold"] == 0
    assert calibration["near_domain"]["questions_with_context_at_threshold"] == 1


def test_the_calibrated_threshold_separates_the_recorded_groups():
    report = ev.load_json(ev.RECALL_REPORT)
    margin = report["calibration"]["margin"]
    assert report["threshold"] == rag.DEFAULT_MIN_SCORE
    assert margin["out_of_domain_max_any_chunk"] < rag.DEFAULT_MIN_SCORE < margin["useful_min_expected_or_secondary"]
    assert report["recall_at_3_with_threshold"] >= ev.RECALL_TARGET
    assert report["useful_secondary_lost"] == []


def test_figures_reads_units_lists_and_thousands():
    text = "programas de 4,\n 8 o 12 semanas, entre 1.800 y 2.400 USD, 30/30/40, el 22% y 15 personas"
    assert ev.figures(text) == [("4", "semana"), ("8", "semana"), ("12", "semana"), ("1800", "USD"),
                                ("2400", "USD"), ("30", None), ("30", None), ("40", None), ("22", "%"), ("15", None)]


CONTEXT = [{"section": "Modelo de Tarifas › Formación corporativa",
            "text": "Programa de 8 semanas: desde 6.200 USD para grupos de hasta 15 personas."}]


@pytest.mark.parametrize("answer, unsupported", [
    ("Desde 6.200 USD para hasta 15 personas, en 8 semanas.", []),
    ("Desde 7.000 USD.", ["7000 USD"]),
    ("Dura 9 semanas.", ["9 semana"]),
    ("Te hacemos un 15 % de descuento.", ["15 %"]),  # 15 está, pero como personas
    ("Cuesta 6.200 USD.\n\nFuentes:\n- objection-handling › 22% me parece caro", []),
])
def test_unsupported_figures_flags_only_new_or_changed_figures(answer, unsupported):
    assert ev.unsupported_figures(answer, CONTEXT, "¿cuánto cuesta?") == unsupported


def test_a_figure_from_the_question_can_be_repeated():
    answer = "No podemos bajar del 22 % al 15 % sin aprobación."
    assert ev.unsupported_figures(answer, [], "¿Podéis bajar la tarifa del 22 % al 15 %?") == []


def test_checks_for_each_group():
    entry = {"expected_source_document": "pricing-model", "must_mention": ["aprobación"]}
    good = "Requiere aprobación de Marcos Ibáñez.\n\nFuentes:\n- pricing-model › Modelo de Tarifas"
    assert all(ev.checks_for("in_domain", entry, good, []).values())
    assert not ev.checks_for("in_domain", entry, good, ["7000 USD"])["faithful"]
    no_info = "La base de conocimiento no tiene información suficiente sobre eso.\n\nFuentes: ninguna"
    assert not ev.checks_for("in_domain", entry, no_info, [])["answers"]
    assert all(ev.checks_for("near_domain", {}, no_info, []).values())
    assert all(ev.checks_for("near_domain", {}, good, []).values())
    assert not ev.checks_for("near_domain", {}, "Sí, tenemos descuento por volumen.", [])["no_information_or_approval"]
    assert all(ev.checks_for("out_of_domain", {}, no_info, []).values())
    assert not ev.checks_for("out_of_domain", {}, no_info.replace("Fuentes: ninguna", "Fuentes:\nninguna"), [])["no_sources"]


IN_DOMAIN = {"id": "q1", "question": "¿cuánto cuesta un programa de 8 semanas?",
             "expected_source_document": "pricing-model", "expected_section": PRICING["section"]}


def test_evaluate_question_runs_query_and_restores_retrieve_and_generate(search, chat):
    original = (rag.retrieve, rag.generate_answer)
    search([(PRICING, 0.66)])
    chat(content="Desde 6.200 USD para hasta 15 personas.\n\nFuentes:\n- pricing-model › Modelo de Tarifas › Formación corporativa")
    result = ev.evaluate_question("in_domain", IN_DOMAIN)
    assert result["passed"] and result["unsupported_figures"] == []
    assert result["retrieved"] == [{"citation": "pricing-model › Modelo de Tarifas › Formación corporativa", "score": 0.66}]
    assert result["query_seconds"] >= result["generation_seconds"] >= 0
    assert (rag.retrieve, rag.generate_answer) == original


def test_evaluate_question_records_errors_without_provider_details(search, chat, monkeypatch):
    original = (rag.retrieve, rag.generate_answer)
    search([(PRICING, 0.66)])
    chat(content="")
    empty = ev.evaluate_question("in_domain", IN_DOMAIN)
    assert empty == {"group": "in_domain", "id": "q1", "question": IN_DOMAIN["question"], "passed": False,
                     "error": "GenerationError: el modelo devolvió una respuesta vacía"}

    class ProviderDown(Exception):
        status_code = 503

    def create(**kwargs):
        raise ProviderDown(f"detalle del proveedor {SECRET}")

    monkeypatch.setattr(ki, "llm_client", lambda settings: SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create))))
    down = ev.evaluate_question("in_domain", IN_DOMAIN)
    assert down["error"] == "ProviderDown (HTTP 503)" and SECRET not in json.dumps(down)
    assert (rag.retrieve, rag.generate_answer) == original


def test_comparison_lists_the_questions_where_models_disagree():
    def report(model, passed):
        questions = [{"id": qid, "passed": ok} for qid, ok in passed.items()]
        return {"generation_model": model, "date": "2026-12-11", "min_score": 0.25,
                "summary": {"passed": sum(passed.values()), "total": len(passed)}, "questions": questions}

    result = ev.comparison([report("a/m1", {"q1": True, "q2": True}), report("b/m2", {"q1": True, "q2": False})])
    assert result["disagreements"] == {"q2": {"a/m1": True, "b/m2": False}}
    assert result["models"]["b/m2"]["passed"] == 1
    assert ev.model_slug("madrid-spain/openrouter/deepseek/deepseek-v4-flash") == "deepseek-v4-flash"


# --- Tiempos de espera, reintentos y causa de un fallo (Fase 6) -----------------------------


def test_the_worst_case_of_a_query_is_bounded():
    worst = (ki.LLM_CONNECT_TIMEOUT_SECONDS + ki.EMBEDDING_TIMEOUT_SECONDS + ki.QDRANT_TIMEOUT_SECONDS
             + ki.LLM_CONNECT_TIMEOUT_SECONDS + ki.GENERATION_TIMEOUT_SECONDS)
    assert worst <= 25


def test_the_interactive_client_never_retries_and_batch_scripts_do(monkeypatch):
    monkeypatch.setattr(ki, "LLM_MAX_RETRIES", 0)
    ki.llm_client.cache_clear()
    settings = ki.llm_settings(ENV)
    try:
        client = ki.llm_client(settings)
        assert client.max_retries == 0
        assert (client.timeout.read, client.timeout.connect) == (ki.GENERATION_TIMEOUT_SECONDS, ki.LLM_CONNECT_TIMEOUT_SECONDS)
        ki.use_batch_retries()
        assert ki.llm_client(settings).max_retries == ki.BATCH_MAX_RETRIES > 0
    finally:
        ki.llm_client.cache_clear()


def test_every_cli_switches_to_batch_retries(monkeypatch):
    calls = []
    monkeypatch.setattr(ki, "use_batch_retries", lambda: calls.append("batch"))
    monkeypatch.setattr(ki, "setup", lambda: (_ for _ in ()).throw(ki.KnowledgeConfigError("falta QDRANT_URL")))
    assert ki.main() == 2
    monkeypatch.setattr(rag, "query", lambda question: "Respuesta.")
    assert rag.main(["¿pregunta?"]) == 0
    monkeypatch.setattr(ev, "run_compare", lambda: 0)
    assert ev.main(["compare"]) == 0
    assert calls == ["batch", "batch", "batch"]


def _response(status: int):
    import httpx  # noqa: PLC0415 (dependencia de openai, presente en el venv de services/api)

    return httpx.Response(status, request=httpx.Request("POST", "http://llm.invalid/v1/embeddings"))


def _failures():
    import httpx  # noqa: PLC0415
    import openai  # noqa: PLC0415
    from qdrant_client.http.exceptions import ResponseHandlingException  # noqa: PLC0415

    request = httpx.Request("POST", "http://llm.invalid/v1/embeddings")
    return {
        "config": [ki.KnowledgeConfigError("falta LLM_API_KEY"), ki.KnowledgeConfigError("RAG_TOP_K no es un int válido")],
        "generation": [rag.GenerationError("el modelo devolvió una respuesta vacía")],
        "rate_limited": [openai.RateLimitError("429", response=_response(429), body=None)],
        "timeout": [openai.APITimeoutError(request=request), ResponseHandlingException(httpx.ReadTimeout("t")),
                    TimeoutError()],
        "unavailable": [openai.InternalServerError("500", response=_response(500), body=None),
                        openai.APIConnectionError(request=request),
                        ResponseHandlingException(httpx.ConnectError("refused")), ValueError("otra cosa")],
    }


@pytest.mark.parametrize("reason", rag.FAILURE_REASONS)
def test_failure_reason_classifies_each_kind_of_error(reason):
    for error in _failures()[reason]:
        assert rag.failure_reason(error) == reason, repr(error)


def test_a_timeout_wrapped_by_another_exception_is_still_a_timeout():
    import httpx  # noqa: PLC0415

    try:
        try:
            raise httpx.ReadTimeout("t")
        except httpx.ReadTimeout as inner:
            raise RuntimeError("envoltorio") from inner
    except RuntimeError as outer:
        assert rag.failure_reason(outer) == "timeout"
