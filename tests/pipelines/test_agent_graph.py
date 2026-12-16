"""Tests unitarios del grafo del agente (Hito 8, Partes 1 y 2), sin red: el RAG y el enrutador son dobles.

Corre con el venv de `services/api`, el único con `langgraph`:

    services/api/.venv/Scripts/python -m pytest tests/pipelines/test_agent_graph.py

Cubre las rutas (respuesta, sin información, pregunta inválida), que los nodos llaman a
`retrieve()` y a `generate_answer()` y nunca a `query()`, la compilación (incluido un grafo roto),
que compilar no necesita la configuración del RAG, que LangSmith no recibe nada, el historial de
checkpoints de una corrida, y el runner: trace en disco (también el de un fallo), liberación del
hilo, retención y la CLI de consulta.

Parte 2: el enrutador (`route_question`) va entre `receive_question` y `retrieve`; aquí es un doble que
siempre elige la base de conocimiento (`KNOWLEDGE_ROUTE`), así que estos tests comprueban que el camino
de la Parte 1 se mantiene con ese nodo en medio. Las rutas a las tools, en `test_agent_tools.py`.
"""

import json
import os
import socket
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Iterator
from typing import NotRequired, TypedDict
from pathlib import Path

import pytest

from agent import cli, no_langsmith, nodes
from agent.graph import (
    COMBINE_ANSWERS,
    COMPOSE_TOOL_ANSWER,
    GENERATE,
    INVALID_QUESTION,
    LOOKUP_INCIDENTS,
    LOOKUP_INVENTORY,
    NO_INFORMATION,
    NODE_NAMES,
    RECEIVE_QUESTION,
    RETRIEVE,
    ROUTE_QUESTION,
    TOOL_FALLBACK,
    GraphStructureError,
    build_graph,
    compile_graph,
)
from agent.runner import AgentRunner, build_runner, run_id_of
from agent.state import NO_INFORMATION_ANSWER, QUESTION_MAX_LENGTH, AgentState
from agent.tracing import TRACE_VERSION, TraceStore, TraceVersionError, trace_node
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

ROOT = Path(__file__).resolve().parents[2]
SERVICES = ROOT / "services"
PIPELINES = ROOT / "data" / "pipelines"

# Lo que devuelve `retrieve()`: el payload de Qdrant (con `company` y `language`) y el `score`. Ficticio.
PRICING_CHUNK = {
    "company": "nexova",
    "source_document": "pricing-model",
    "section": "Modelo de Tarifas › Formación corporativa",
    "language": "es",
    "chunk_index": 2,
    "text": "Texto ficticio del chunk.",
    "score": 0.71,
}
ANSWER = "Respuesta ficticia.\n\nFuentes:\n- pricing-model › Modelo de Tarifas › Formación corporativa"


class FakeRag:
    """Doble de `knowledge_rag`: registra las llamadas y falla si alguien llama a `query()`."""

    def __init__(self, chunks: list[dict] | None = None, *, fail_on: str | None = None) -> None:
        self.chunks = list(chunks or [])
        self.fail_on = fail_on
        self.calls: list[tuple] = []

    def retrieve(self, query: str) -> list[dict]:
        self.calls.append(("retrieve", query))
        if self.fail_on == "retrieve":
            raise ConnectionError("qdrant caído (simulado)")
        return [dict(chunk) for chunk in self.chunks]

    def generate_answer(self, question: str, context: list[dict]) -> str:
        self.calls.append(("generate_answer", question, context))
        if self.fail_on == "generate_answer":
            raise TimeoutError("el modelo no responde (simulado)")
        return ANSWER

    def query(self, question: str) -> str:  # pragma: no cover - si se llama, el test falla
        raise AssertionError("ningún nodo debe llamar a query()")


def KNOWLEDGE_ROUTE(question: str) -> str:  # noqa: N802 (un doble del modelo del enrutador)
    """El enrutador doble: siempre la base de conocimiento, como un modelo que no ve ninguna tool."""
    return '{"sources": ["knowledge"], "incidents": null, "inventory": null, "knowledge_question": null}'


def run(rag: FakeRag, question: object) -> dict:
    return compile_graph(build_graph(lambda: rag, route_model=KNOWLEDGE_ROUTE)).invoke(
        {"run_id": "run-test", "question": question})


# --- Rutas -------------------------------------------------------------------------------------


def test_a_question_with_context_is_retrieved_once_and_then_answered() -> None:
    rag = FakeRag([PRICING_CHUNK])
    state = run(rag, "¿Cuánto cuesta un programa de formación de 8 semanas?")

    assert [call[0] for call in rag.calls] == ["retrieve", "generate_answer"]
    assert state["outcome"] == "answered"
    assert state["answer"] == ANSWER
    assert state["error"] is None


def test_generate_receives_the_retrieved_chunks_without_company_or_language() -> None:
    rag = FakeRag([PRICING_CHUNK])
    state = run(rag, "¿Cuánto cuesta?")

    expected = {key: PRICING_CHUNK[key] for key in ("source_document", "section", "chunk_index", "score", "text")}
    assert state["chunks"] == [expected]
    _, question, context = rag.calls[1]
    assert question == "¿Cuánto cuesta?"
    assert context == [expected]


def test_no_chunks_goes_to_no_information_without_calling_the_model() -> None:
    rag = FakeRag([])
    state = run(rag, "¿Qué tiempo hará mañana en Valencia?")

    assert [call[0] for call in rag.calls] == ["retrieve"]
    assert state["outcome"] == "no_information"
    assert state["answer"] == NO_INFORMATION_ANSWER
    assert state["answer"].startswith("La base de conocimiento no tiene información suficiente")
    assert state["answer"].endswith("Fuentes: ninguna")


@pytest.mark.parametrize("question", ["", "   ", "\n\t ", None, 42])
def test_an_empty_question_goes_to_invalid_question_without_retrieving(question: object) -> None:
    rag = FakeRag([PRICING_CHUNK])
    state = run(rag, question)

    assert rag.calls == []
    assert state["outcome"] == "invalid_question"
    assert state["error"] == "question_empty"
    assert state["answer"] is None


def test_a_question_over_the_limit_is_invalid_and_one_at_the_limit_is_not() -> None:
    too_long = FakeRag([PRICING_CHUNK])
    state = run(too_long, "a" * (QUESTION_MAX_LENGTH + 1))
    assert (state["outcome"], state["error"], too_long.calls) == ("invalid_question", "question_too_long", [])

    at_limit = FakeRag([PRICING_CHUNK])
    assert run(at_limit, "a" * QUESTION_MAX_LENGTH)["outcome"] == "answered"


def test_the_question_is_normalised_before_retrieving() -> None:
    rag = FakeRag([PRICING_CHUNK])
    state = run(rag, "  ¿Cuánto   cuesta\nun programa?\t")

    assert state["question"] == "¿Cuánto cuesta un programa?"
    assert rag.calls[0] == ("retrieve", "¿Cuánto cuesta un programa?")


@pytest.mark.parametrize("failing_step", ["retrieve", "generate_answer"])
def test_a_failure_in_a_step_propagates_unchanged(failing_step: str) -> None:
    rag = FakeRag([PRICING_CHUNK], fail_on=failing_step)
    expected = ConnectionError if failing_step == "retrieve" else TimeoutError
    with pytest.raises(expected):
        run(rag, "¿Cuánto cuesta?")


def test_routing_functions_read_the_state() -> None:
    assert nodes.route_after_question({"run_id": "r", "question": "", "error": "question_empty"}) == INVALID_QUESTION
    assert nodes.route_after_question({"run_id": "r", "question": "q", "error": None}) == ROUTE_QUESTION
    assert nodes.route_after_retrieve({"run_id": "r", "question": "q", "chunks": []}) == NO_INFORMATION
    assert nodes.route_after_retrieve({"run_id": "r", "question": "q", "chunks": [PRICING_CHUNK]}) == GENERATE  # type: ignore[list-item]


def test_the_default_loader_is_the_real_knowledge_rag_module() -> None:
    rag = nodes.load_knowledge_rag()
    assert Path(rag.__file__).resolve() == PIPELINES / "knowledge_rag.py"  # type: ignore[attr-defined]
    assert callable(rag.retrieve) and callable(rag.generate_answer)


# --- Estructura y compilación ------------------------------------------------------------------


def test_the_compiled_graph_has_these_nodes_and_these_edges() -> None:
    drawn = compile_graph(build_graph(lambda: FakeRag(), route_model=KNOWLEDGE_ROUTE)).get_graph()
    assert set(drawn.nodes) == {START, END, *NODE_NAMES}
    edges = {(edge.source, edge.target, edge.conditional) for edge in drawn.edges}
    assert edges == {
        (START, RECEIVE_QUESTION, False),
        (RECEIVE_QUESTION, ROUTE_QUESTION, True),
        (RECEIVE_QUESTION, INVALID_QUESTION, True),
        (ROUTE_QUESTION, LOOKUP_INCIDENTS, True),
        (ROUTE_QUESTION, LOOKUP_INVENTORY, True),
        (ROUTE_QUESTION, RETRIEVE, True),
        (LOOKUP_INCIDENTS, COMPOSE_TOOL_ANSWER, True),
        (LOOKUP_INCIDENTS, TOOL_FALLBACK, True),
        (LOOKUP_INVENTORY, COMPOSE_TOOL_ANSWER, True),
        (LOOKUP_INVENTORY, TOOL_FALLBACK, True),
        (COMPOSE_TOOL_ANSWER, RETRIEVE, True),
        (COMPOSE_TOOL_ANSWER, END, True),
        (TOOL_FALLBACK, RETRIEVE, True),
        (TOOL_FALLBACK, END, True),
        (RETRIEVE, GENERATE, True),
        (RETRIEVE, NO_INFORMATION, True),
        (GENERATE, COMBINE_ANSWERS, True),
        (GENERATE, END, True),
        (NO_INFORMATION, COMBINE_ANSWERS, True),
        (NO_INFORMATION, END, True),
        (COMBINE_ANSWERS, END, False),
        (INVALID_QUESTION, END, False),
    }


def _small_graph() -> StateGraph:
    graph = StateGraph(AgentState)
    graph.add_node("a", lambda state: {})
    graph.add_edge(START, "a")
    return graph


def test_an_edge_to_a_missing_node_fails_to_compile() -> None:
    graph = _small_graph()
    graph.add_edge("a", "missing")
    with pytest.raises(GraphStructureError, match="missing"):
        compile_graph(graph)


def test_a_conditional_destination_that_does_not_exist_fails_to_compile() -> None:
    graph = _small_graph()
    graph.add_conditional_edges("a", lambda state: "x", {"x": "missing"})
    with pytest.raises(GraphStructureError, match="missing"):
        compile_graph(graph)


def test_an_unconnected_node_fails_to_compile() -> None:
    """langgraph 1.3 lo compila sin quejarse; `compile_graph` no."""
    graph = _small_graph()
    graph.add_edge("a", END)
    graph.add_node("lonely", lambda state: {})
    graph.compile()  # langgraph solo: compila
    with pytest.raises(GraphStructureError, match="lonely"):
        compile_graph(graph)


class _StateWithoutChunks(TypedDict):
    run_id: str
    question: str
    answer: NotRequired[str | None]
    outcome: NotRequired[str]
    error: NotRequired[str]


class _StateWithChunksAsText(TypedDict):
    run_id: str
    question: str
    chunks: NotRequired[str]
    answer: NotRequired[str | None]
    outcome: NotRequired[str]
    error: NotRequired[str]


def _graph_over(schema: object) -> StateGraph:
    graph = StateGraph(schema)
    graph.add_node("a", lambda state: {})
    graph.add_edge(START, "a")
    graph.add_edge("a", END)
    return graph


@pytest.mark.parametrize("schema", [dict, int])
def test_a_state_that_is_not_a_typeddict_fails_to_compile(schema: type) -> None:
    """langgraph 1.3 compila un estado `dict` o `int` (un único canal `__root__`); `compile_graph` no."""
    graph = _graph_over(schema)
    graph.compile()  # langgraph solo: compila
    with pytest.raises(GraphStructureError, match="no es un TypedDict"):
        compile_graph(graph)


def test_a_state_without_a_key_of_agent_state_fails_to_compile() -> None:
    graph = _graph_over(_StateWithoutChunks)
    graph.compile()  # langgraph solo: compila
    with pytest.raises(GraphStructureError, match="falta 'chunks'"):
        compile_graph(graph)


def test_a_state_with_a_wrongly_typed_key_fails_to_compile() -> None:
    with pytest.raises(GraphStructureError, match="'chunks' es"):
        compile_graph(_graph_over(_StateWithChunksAsText))


def test_the_agent_graph_state_is_agent_state() -> None:
    assert build_graph(lambda: FakeRag()).state_schema is AgentState


def _run_python(code: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    """Proceso limpio (`-I`) con `services/` y `data/pipelines` en la ruta, como la imagen."""
    prelude = f"import sys; sys.path[:0] = [{str(SERVICES)!r}, {str(PIPELINES)!r}]\n"
    return subprocess.run([sys.executable, "-I", "-c", prelude + code], capture_output=True, text=True,
                          timeout=120, env=env, stdin=subprocess.DEVNULL)


def test_compiling_needs_no_rag_configuration_and_does_not_import_knowledge_rag() -> None:
    """Con `RAG_TOP_K` inválida, importar `knowledge_rag` fallaría: compilar no lo importa (ni
    `knowledge_index`, que usa el enrutador); correr, sí."""
    env = {key: value for key, value in os.environ.items()
           if key not in ("LLM_BASE_URL", "LLM_API_KEY", "EMBEDDING_MODEL", "GENERATION_MODEL", "QDRANT_URL")}
    env["RAG_TOP_K"] = "no-es-un-numero"
    code = (
        "from agent.graph import compile_graph\n"
        "graph = compile_graph()\n"
        "print('COMPILED', 'knowledge_rag' in sys.modules, 'knowledge_index' in sys.modules)\n"
        "try:\n"
        "    graph.invoke({'run_id': 'r', 'question': '¿Cuánto cuesta?'})\n"
        "except Exception as error:\n"
        "    print('RUN', type(error).__name__)\n"
    )
    result = _run_python(code, env)
    assert result.returncode == 0, result.stderr
    # Sin la configuración del LLM, el enrutador vuelve a la ruta de conocimiento y el RAG falla al importarse.
    assert result.stdout.split() == ["COMPILED", "False", "False", "RUN", "KnowledgeConfigError"]


# --- LangSmith: nada sale del proceso ----------------------------------------------------------


@pytest.fixture
def fake_langsmith() -> Iterator[tuple[str, list[bytes]]]:
    """Un endpoint HTTP local que acepta y cuenta conexiones (lo que LangSmith enviaría)."""
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(16)
    server.settimeout(0.2)
    received: list[bytes] = []
    stop = threading.Event()

    def serve() -> None:
        while not stop.is_set():
            try:
                connection, _ = server.accept()
            except (TimeoutError, OSError):
                continue
            with connection:
                received.append(connection.recv(65536)[:80])
                connection.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 2\r\n\r\n{}")

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.getsockname()[1]}", received
    stop.set()
    thread.join(timeout=2)
    server.close()


def _langsmith_env(endpoint: str) -> dict[str, str]:
    """LangSmith encendido con una clave ficticia hacia el endpoint local. Sin las banderas que este mismo
    proceso apagó al importar `agent.graph`: el proceso hijo parte de un entorno que lo activa."""
    environ = {key: value for key, value in os.environ.items() if key not in no_langsmith.TRACING_SWITCHES}
    return {**environ, "LANGSMITH_TRACING": "true", "LANGCHAIN_TRACING_V2": "true",
            "LANGSMITH_API_KEY": "lsv2_clave_ficticia", "LANGSMITH_ENDPOINT": endpoint}


def test_langsmith_receives_nothing_even_when_the_environment_switches_it_on(fake_langsmith) -> None:
    endpoint, received = fake_langsmith
    # Control: un grafo de langgraph sin el paquete `agent` sí envía al endpoint (el test detecta el envío).
    control = _run_python(
        "from langgraph.graph import StateGraph, START, END\n"
        "graph = StateGraph(dict); graph.add_node('a', lambda s: {}); graph.add_edge(START, 'a'); graph.add_edge('a', END)\n"
        "graph.compile().invoke({'q': 'x'})\n",
        _langsmith_env(endpoint),
    )
    assert control.returncode == 0, control.stderr
    time.sleep(1)
    assert received, "el control no envió nada: el test no podría detectar un envío"

    received.clear()
    agent = _run_python(
        "from agent.graph import build_graph, compile_graph\n"
        "class Rag:\n"
        "    def retrieve(self, query): return [{'source_document': 'd', 'section': 's', 'chunk_index': 0, 'score': 0.9, 'text': 't'}]\n"
        "    def generate_answer(self, question, context): return 'respuesta'\n"
        "route = lambda question: '{\"sources\": [\"knowledge\"]}'\n"
        "print(compile_graph(build_graph(lambda: Rag(), route_model=route)).invoke({'run_id': 'r', 'question': 'hola'})['outcome'])\n",
        _langsmith_env(endpoint),
    )
    assert agent.returncode == 0, agent.stderr
    assert agent.stdout.strip() == "answered"
    time.sleep(1)
    assert received == []


# --- Checkpointing -----------------------------------------------------------------------------


def _history(rag: FakeRag, question: str) -> list:
    graph = compile_graph(build_graph(lambda: rag, route_model=KNOWLEDGE_ROUTE), checkpointer=InMemorySaver())
    config = {"configurable": {"thread_id": "thread-test"}}
    graph.invoke({"run_id": "thread-test", "question": question}, config)
    return list(reversed(list(graph.get_state_history(config))))  # del más antiguo al más reciente


def test_checkpoint_history_has_one_entry_per_transition_of_an_answered_run() -> None:
    history = _history(FakeRag([PRICING_CHUNK]), "¿Cuánto cuesta?")

    assert [snapshot.next for snapshot in history] == [
        ("__start__",), (RECEIVE_QUESTION,), (ROUTE_QUESTION,), (RETRIEVE,), (GENERATE,), ()]
    assert [snapshot.metadata["step"] for snapshot in history] == [-1, 0, 1, 2, 3, 4]
    assert history[3].values["route"]["sources"] == ["knowledge"]
    assert "chunks" not in history[3].values and len(history[4].values["chunks"]) == 1
    assert "answer" not in history[4].values and history[5].values["answer"] == ANSWER
    assert history[5].values["outcome"] == "answered"


def test_checkpoint_history_of_a_run_without_context_ends_in_no_information() -> None:
    history = _history(FakeRag([]), "¿Qué tiempo hará mañana en Valencia?")

    assert [snapshot.next for snapshot in history] == [
        ("__start__",), (RECEIVE_QUESTION,), (ROUTE_QUESTION,), (RETRIEVE,), (NO_INFORMATION,), ()]


# --- Runner y trace ----------------------------------------------------------------------------

RAG_SETTINGS = {"generation_model": "modelo-ficticio", "min_score": 0.25, "top_k": 5}


def _runner(rag: FakeRag, directory: Path, max_traces: int = 500) -> AgentRunner:
    return build_runner(directory, load_rag=lambda: rag, route_model=KNOWLEDGE_ROUTE, max_traces=max_traces,
                        settings=lambda: RAG_SETTINGS)


def _threads(runner: AgentRunner) -> set[str]:
    saver = runner.graph.checkpointer
    assert isinstance(saver, InMemorySaver)
    return set(saver.storage)


def test_an_answered_run_leaves_a_trace_and_releases_its_thread(tmp_path: Path) -> None:
    runner = _runner(FakeRag([PRICING_CHUNK]), tmp_path)
    result = runner.run("  ¿Cuánto cuesta un programa de formación de 8 semanas?  ")

    assert (result.outcome, result.answer, result.error) == ("answered", ANSWER, None)
    assert str(uuid.UUID(result.run_id)) == result.run_id
    assert _threads(runner) == set()

    trace = json.loads((tmp_path / f"{result.run_id}.json").read_text(encoding="utf-8"))
    assert trace["run_id"] == result.run_id
    assert trace["question"] == "¿Cuánto cuesta un programa de formación de 8 semanas?"
    assert (trace["generation_model"], trace["min_score"], trace["top_k"]) == ("modelo-ficticio", 0.25, 5)
    assert (trace["outcome"], trace["answer"], trace["error"]) == ("answered", ANSWER, None)
    assert trace["path"] == [RECEIVE_QUESTION, ROUTE_QUESTION, RETRIEVE, GENERATE]
    assert [node["route"] for node in trace["nodes"]] == [ROUTE_QUESTION, RETRIEVE, GENERATE, "__end__"]
    assert all(node["error"] is None and node["duration_ms"] >= 0 and node["started_at"] for node in trace["nodes"])
    retrieve = trace["nodes"][2]["result"]
    assert retrieve == {"chunks": 1, "sources": [
        {"source_document": "pricing-model", "section": "Modelo de Tarifas › Formación corporativa", "score": 0.71}]}
    assert trace["nodes"][3]["result"] == {"answer_length": len(ANSWER), "answer": ANSWER, "outcome": "answered"}
    assert PRICING_CHUNK["text"] not in json.dumps(trace, ensure_ascii=False)
    assert trace["trace_version"] == TRACE_VERSION == 3
    assert trace["sources_used"] == ["knowledge"]
    assert trace["route"]["sources"] == ["knowledge"] and trace["route"]["router_fallback"] is False
    assert trace["nodes"][1]["result"] == {"route": trace["route"]}


def _transitions(trace: dict) -> list[tuple]:
    return [(checkpoint["step"], checkpoint["source"], checkpoint["written_by"], checkpoint["next"])
            for checkpoint in trace["checkpoints"]]


def test_the_trace_keeps_one_checkpoint_per_transition_read_before_the_thread_is_released(tmp_path: Path) -> None:
    runner = _runner(FakeRag([PRICING_CHUNK]), tmp_path)
    result = runner.run("¿Cuánto cuesta un programa de formación de 8 semanas?")

    assert _threads(runner) == set()  # el hilo ya no existe; sus checkpoints están en el trace
    trace = json.loads((tmp_path / f"{result.run_id}.json").read_text(encoding="utf-8"))
    assert _transitions(trace) == [
        (-1, "input", None, ["__start__"]),
        (0, "loop", "__start__", [RECEIVE_QUESTION]),
        (1, "loop", RECEIVE_QUESTION, [ROUTE_QUESTION]),
        (2, "loop", ROUTE_QUESTION, [RETRIEVE]),
        (3, "loop", RETRIEVE, [GENERATE]),
        (4, "loop", GENERATE, []),
    ]
    ids = [checkpoint["checkpoint_id"] for checkpoint in trace["checkpoints"]]
    assert len(set(ids)) == len(ids) and ids == sorted(ids)  # ids de langgraph: crecen con el tiempo
    assert set(trace["checkpoints"][0]) == {"checkpoint_id", "step", "source", "written_by", "next"}


def test_an_invalid_question_has_its_checkpoints_too(tmp_path: Path) -> None:
    result = _runner(FakeRag([PRICING_CHUNK]), tmp_path).run("   ")
    trace = json.loads((tmp_path / f"{result.run_id}.json").read_text(encoding="utf-8"))
    assert [entry[2:] for entry in _transitions(trace)] == [
        (None, ["__start__"]), ("__start__", [RECEIVE_QUESTION]), (RECEIVE_QUESTION, [INVALID_QUESTION]),
        (INVALID_QUESTION, []),
    ]


def test_an_invalid_question_leaves_its_trace_without_retrieving(tmp_path: Path) -> None:
    rag = FakeRag([PRICING_CHUNK])
    result = _runner(rag, tmp_path).run("   ")

    assert (result.outcome, result.answer, result.error, rag.calls) == ("invalid_question", None, "question_empty", [])
    trace = json.loads((tmp_path / f"{result.run_id}.json").read_text(encoding="utf-8"))
    assert trace["path"] == [RECEIVE_QUESTION, INVALID_QUESTION]
    assert trace["nodes"][1]["result"] == {"answer_length": 0, "answer": None, "outcome": "invalid_question",
                                           "error": "question_empty"}


def test_a_failed_node_is_in_the_trace_with_its_class_and_no_answer(tmp_path: Path) -> None:
    runner = _runner(FakeRag([PRICING_CHUNK], fail_on="retrieve"), tmp_path)
    with pytest.raises(ConnectionError) as raised:
        runner.run("¿Cuánto cuesta?")

    run_id = run_id_of(raised.value)
    assert run_id is not None and _threads(runner) == set()
    trace = json.loads((tmp_path / f"{run_id}.json").read_text(encoding="utf-8"))
    assert (trace["outcome"], trace["answer"]) == ("failed", None)
    assert trace["error"] == {"node": RETRIEVE, "class": "ConnectionError"}
    assert trace["path"] == [RECEIVE_QUESTION, ROUTE_QUESTION, RETRIEVE]
    assert trace["nodes"][2]["error"] == "ConnectionError" and trace["nodes"][2]["result"] is None
    assert trace["nodes"][2]["route"] is None
    assert "simulado" not in json.dumps(trace, ensure_ascii=False)  # nunca el mensaje de la excepción
    # El último checkpoint es el anterior al nodo que falló: `retrieve` no llegó a escribir el suyo.
    assert [entry[2:] for entry in _transitions(trace)] == [
        (None, ["__start__"]), ("__start__", [RECEIVE_QUESTION]), (RECEIVE_QUESTION, [ROUTE_QUESTION]),
        (ROUTE_QUESTION, [RETRIEVE]),
    ]


def test_without_a_checkpointer_the_trace_says_so(tmp_path: Path) -> None:
    graph = compile_graph(build_graph(lambda: FakeRag([PRICING_CHUNK]), route_model=KNOWLEDGE_ROUTE, wrap=trace_node))
    result = AgentRunner(graph, TraceStore(tmp_path), lambda: RAG_SETTINGS).run("¿Cuánto cuesta?")
    trace = json.loads((tmp_path / f"{result.run_id}.json").read_text(encoding="utf-8"))
    assert result.answer == ANSWER and trace["checkpoints"] is None


def test_checkpoints_that_cannot_be_read_do_not_lose_the_trace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                caplog: pytest.LogCaptureFixture) -> None:
    runner = _runner(FakeRag([PRICING_CHUNK]), tmp_path)

    def broken_history(config: object) -> object:
        raise RuntimeError("historial roto")

    monkeypatch.setattr(runner.graph, "get_state_history", broken_history)
    with caplog.at_level("WARNING", logger="nexova.agent"):
        result = runner.run("¿Cuánto cuesta?")
    trace = json.loads((tmp_path / f"{result.run_id}.json").read_text(encoding="utf-8"))
    assert result.answer == ANSWER and trace["checkpoints"] is None and _threads(runner) == set()
    assert f"agent checkpoints not read: run_id={result.run_id} error=RuntimeError" in caplog.text
    assert "historial roto" not in caplog.text


def test_retention_keeps_only_the_newest_traces(tmp_path: Path) -> None:
    runner = _runner(FakeRag([]), tmp_path, max_traces=3)
    run_ids = []
    for index in range(5):
        run_ids.append(runner.run(f"pregunta {index}").run_id)
        time.sleep(0.02)
    assert {path.stem for path in tmp_path.glob("*.json")} == set(run_ids[-3:])


def test_a_trace_that_cannot_be_written_does_not_lose_the_answer(tmp_path: Path) -> None:
    not_a_directory = tmp_path / "file"
    not_a_directory.write_text("", encoding="utf-8")
    runner = _runner(FakeRag([PRICING_CHUNK]), not_a_directory)
    result = runner.run("¿Cuánto cuesta?")
    assert result.answer == ANSWER and _threads(runner) == set()


def test_without_a_recorder_the_traced_graph_still_runs() -> None:
    graph = compile_graph(build_graph(lambda: FakeRag([PRICING_CHUNK]), route_model=KNOWLEDGE_ROUTE, wrap=trace_node))
    assert graph.invoke({"run_id": "r", "question": "¿Cuánto cuesta?"})["outcome"] == "answered"


def _write_trace(directory: Path, trace: dict) -> None:
    (directory / f"{trace['run_id']}.json").write_text(json.dumps(trace, ensure_ascii=False), encoding="utf-8")


def _version_1_trace() -> dict:
    """Un trace como los que guardaba la versión 1 (sin `checkpoints`)."""
    return {"trace_version": 1, "run_id": str(uuid.uuid4()), "created_at": "2026-12-14T18:13:25.406+00:00",
            "question": "¿Cuánto cuesta?", "question_length": 15, "generation_model": "modelo-ficticio",
            "min_score": 0.25, "top_k": 5, "outcome": "no_information", "answer": NO_INFORMATION_ANSWER,
            "error": None, "duration_ms": 12.0, "path": [RECEIVE_QUESTION, RETRIEVE, NO_INFORMATION], "nodes": []}


def test_version_1_traces_are_still_read(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    old = _version_1_trace()
    _write_trace(tmp_path, old)
    assert TraceStore(tmp_path).load(old["run_id"]) == old
    assert cli.main(["--traces-dir", str(tmp_path), "show", old["run_id"]]) == 0
    assert json.loads(capsys.readouterr().out) == old
    assert cli.main(["--traces-dir", str(tmp_path), "list"]) == 0
    line = capsys.readouterr().out
    assert old["run_id"] in line and " knowledge " in line  # sin `sources_used`: deducidas del `path`


def test_an_unknown_trace_version_is_refused_by_show_and_skipped_by_list(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    future = {**_version_1_trace(), "trace_version": 99}
    readable = _version_1_trace()
    _write_trace(tmp_path, future)
    _write_trace(tmp_path, readable)
    with pytest.raises(TraceVersionError, match="99"):
        TraceStore(tmp_path).load(future["run_id"])
    assert cli.main(["--traces-dir", str(tmp_path), "show", future["run_id"]]) == 1
    assert "trace_version 99" in capsys.readouterr().err
    assert [trace["run_id"] for trace in TraceStore(tmp_path).latest()] == [readable["run_id"]]


def test_the_store_only_accepts_uuid_run_ids(tmp_path: Path) -> None:
    store = TraceStore(tmp_path)
    for bad in ("../secrets", "not-a-uuid", ""):
        with pytest.raises(ValueError):
            store.path(bad)


def test_cli_shows_and_lists_traces(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    result = _runner(FakeRag([PRICING_CHUNK]), tmp_path).run("¿Cuánto cuesta?")

    assert cli.main(["--traces-dir", str(tmp_path), "show", result.run_id]) == 0
    assert json.loads(capsys.readouterr().out)["run_id"] == result.run_id
    assert cli.main(["--traces-dir", str(tmp_path), "list"]) == 0
    assert result.run_id in capsys.readouterr().out
    assert cli.main(["--traces-dir", str(tmp_path), "show", str(uuid.uuid4())]) == 1
    assert cli.main(["--traces-dir", str(tmp_path), "show", "../secrets"]) == 2
