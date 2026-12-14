"""`POST /agent/query` (Hito 8, Parte 1; SPECS Parte L) con el grafo real y el RAG simulado.

El runner es el de producción (`agent.runner.build_runner`: grafo compilado, `InMemorySaver` y
trace), con un doble de `knowledge_rag` (`retrieve`/`generate_answer`) y los traces en una carpeta
temporal: ningún test llama al proveedor ni a Qdrant ni escribe en `services/api/data`. Los errores
son los reales del SDK de OpenAI, de qdrant-client y de `knowledge_*.py` (`FAILURES` de
`test_knowledge_api.py`), lanzados desde un nodo del grafo.
"""

import dataclasses
import inspect
import json
import tempfile
import unittest
import uuid
from pathlib import Path

import httpx
from agent.runner import AgentRunner, RunResult, build_runner
from agent.state import NO_INFORMATION_ANSWER
from agent.state import QUESTION_MAX_LENGTH as AGENT_QUESTION_MAX_LENGTH
from langgraph.checkpoint.memory import InMemorySaver

from app.core.config import DEFAULT_AGENT_TRACES_DIR, Settings
from app.modules.agent import router as agent_router_module
from app.modules.knowledge.schemas import QUESTION_MAX_LENGTH

from .support import capture_logs, make_client
from .test_knowledge_api import FAILURES, MODEL, SECRET_URL

URL = "/agent/query"
ANSWER = "Un programa de 8 semanas cuesta 9.500 USD (ficticio).\n\nFuentes:\n- pricing-model › Modelo de Tarifas › Formación"
CHUNK = {"company": "nexova", "source_document": "pricing-model", "section": "Modelo de Tarifas › Formación",
         "language": "es", "chunk_index": 2, "score": 0.7, "text": "Texto ficticio del chunk."}


class FakeRag:
    def __init__(self) -> None:
        self.chunks: list[dict] = [CHUNK]
        self.error: BaseException | None = None
        self.fail_in = "retrieve"
        self.calls: list[tuple[str, str]] = []

    def retrieve(self, query: str) -> list[dict]:
        self.calls.append(("retrieve", query))
        if self.error is not None and self.fail_in == "retrieve":
            raise self.error
        return [dict(chunk) for chunk in self.chunks]

    def generate_answer(self, question: str, context: list[dict]) -> str:
        self.calls.append(("generate_answer", question))
        if self.error is not None and self.fail_in == "generate_answer":
            raise self.error
        return ANSWER


def knowledge_route(question: str) -> str:
    """Doble del modelo del enrutador (Parte 2): siempre la base de conocimiento."""
    return '{"sources": ["knowledge"], "incidents": null, "inventory": null, "knowledge_question": null}'


class AgentCase(unittest.TestCase):
    def setUp(self) -> None:
        self.client = make_client()
        self.addCleanup(self.client.auth_dir.cleanup)  # type: ignore[attr-defined]
        traces = tempfile.TemporaryDirectory()
        self.addCleanup(traces.cleanup)
        self.traces = Path(traces.name)
        self.rag = FakeRag()
        self.runner = build_runner(self.traces, load_rag=lambda: self.rag, route_model=knowledge_route,
                                   settings=lambda: {"generation_model": "modelo-ficticio", "min_score": 0.25, "top_k": 5})
        self.client.app.state.agent_runner = self.runner  # type: ignore[attr-defined]

    def ask(self, body: object) -> httpx.Response:
        return self.client.post(URL, json=body)

    def trace(self, run_id: str) -> dict:
        return json.loads((self.traces / f"{run_id}.json").read_text(encoding="utf-8"))


class AnswerTests(AgentCase):
    def test_200_returns_only_the_answer_and_the_run_id(self) -> None:
        response = self.ask({"question": "¿Cuánto cuesta un programa de formación de 8 semanas?"})
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(set(body), {"answer", "run_id"})
        self.assertEqual(body["answer"], ANSWER)
        self.assertEqual(str(uuid.UUID(body["run_id"])), body["run_id"])
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        for leak in ("score", "chunk", "Texto ficticio", "retrieve"):
            self.assertNotIn(leak, response.text)

    def test_the_run_leaves_its_trace_and_no_checkpoint(self) -> None:
        run_id = self.ask({"question": "  ¿Cuánto cuesta?  "}).json()["run_id"]
        trace = self.trace(run_id)
        self.assertEqual(trace["path"], ["receive_question", "route_question", "retrieve", "generate"])
        self.assertEqual(trace["question"], "¿Cuánto cuesta?")
        self.assertEqual(trace["answer"], ANSWER)
        saver = self.runner.graph.checkpointer
        assert isinstance(saver, InMemorySaver)
        self.assertEqual(dict(saver.storage), {})

    def test_the_graph_retrieves_once_and_generates_once(self) -> None:
        self.ask({"question": "  ¿Qué pasa si la terna no me convence?\n"})
        self.assertEqual(self.rag.calls, [("retrieve", "¿Qué pasa si la terna no me convence?"),
                                          ("generate_answer", "¿Qué pasa si la terna no me convence?")])

    def test_no_chunks_answers_without_calling_the_model(self) -> None:
        self.rag.chunks = []
        response = self.ask({"question": "¿Qué tiempo hará mañana en Valencia?"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["answer"], NO_INFORMATION_ANSWER)
        self.assertEqual([call[0] for call in self.rag.calls], ["retrieve"])

    def test_the_question_at_the_maximum_length_is_accepted(self) -> None:
        self.assertEqual(self.ask({"question": "a" * QUESTION_MAX_LENGTH}).status_code, 200)

    def test_each_run_has_its_own_run_id(self) -> None:
        run_ids = {self.ask({"question": "¿Cuánto cuesta?"}).json()["run_id"] for _ in range(3)}
        self.assertEqual(len(run_ids), 3)


class AuthenticationTests(AgentCase):
    def test_401_without_token_and_the_graph_does_not_run(self) -> None:
        del self.client.headers["Authorization"]
        response = self.ask({"question": "¿Cuánto cuesta?"})
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["code"], "not_authenticated")
        self.assertEqual(self.rag.calls, [])
        self.assertEqual(list(self.traces.iterdir()), [])

    def test_401_wins_over_an_invalid_body(self) -> None:
        del self.client.headers["Authorization"]
        self.assertEqual(self.ask({}).status_code, 401)


class ValidationTests(AgentCase):
    INVALID: dict[str, object] = {
        "empty body": {},
        "empty question": {"question": ""},
        "only spaces": {"question": "   \n\t "},
        "too long": {"question": "a" * (QUESTION_MAX_LENGTH + 1)},
        "not a string": {"question": 42},
        "null": {"question": None},
        "extra field": {"question": "¿Cuánto cuesta?", "run_id": "otro"},
        "not an object": ["¿Cuánto cuesta?"],
    }

    def test_422_before_the_graph_for_each_invalid_body(self) -> None:
        for name, body in self.INVALID.items():
            with self.subTest(name):
                response = self.ask(body)
                self.assertEqual(response.status_code, 422, response.text)
                self.assertEqual(response.json()["code"], "validation_error")
        self.assertEqual(self.rag.calls, [])
        self.assertEqual(list(self.traces.iterdir()), [])

    def test_the_agent_and_the_endpoint_share_the_question_limit(self) -> None:
        self.assertEqual(AGENT_QUESTION_MAX_LENGTH, QUESTION_MAX_LENGTH)

    def test_an_invalid_outcome_from_the_runner_is_a_422_not_a_200(self) -> None:
        """Inalcanzable por HTTP (Pydantic valida antes), pero nunca un 200 sin respuesta."""

        class InvalidRunner:
            def run(self, question: str) -> RunResult:
                return RunResult(run_id=str(uuid.uuid4()), answer=None, outcome="invalid_question", error="question_too_long")

        self.client.app.state.agent_runner = InvalidRunner()  # type: ignore[attr-defined]
        response = self.ask({"question": "¿Cuánto cuesta?"})
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json(), {"detail": "La pregunta supera los 500 caracteres.", "code": "validation_error"})


class FailureTests(AgentCase):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(capture_logs())

    def test_each_failure_in_each_node_is_the_knowledge_503(self) -> None:
        for node in ("retrieve", "generate_answer"):
            for name, (make_error, code) in FAILURES.items():
                with self.subTest(node=node, failure=name):
                    self.rag.fail_in, self.rag.error = node, make_error()
                    response = self.ask({"question": "¿Cuánto cuesta?"})
                    self.assertEqual(response.status_code, 503, response.text)
                    self.assertEqual(set(response.json()), {"detail", "code"})
                    self.assertEqual(response.json()["code"], code)
                    self.assertEqual(response.headers["Cache-Control"], "no-store")
                    for leak in (SECRET_URL, "llm.invalid", MODEL, "Traceback", "run_id", "http://", "https://"):
                        self.assertNotIn(leak, response.text)

    def test_rate_limit_keeps_its_retry_after(self) -> None:
        self.rag.error = FAILURES["provider_rate_limit"][0]()
        self.assertEqual(self.ask({"question": "¿Cuánto cuesta?"}).headers["Retry-After"], "60")

    def test_the_failure_is_logged_by_core_errors_and_traced_with_its_class_only(self) -> None:
        self.rag.fail_in, self.rag.error = "generate_answer", FAILURES["provider_timeout"][0]()
        with capture_logs() as logs:
            self.ask({"question": "¿Pregunta-confidencial?"})
        self.assertIn("knowledge query failed: reason=timeout error=APITimeoutError", logs.text())
        self.assertNotIn("Pregunta-confidencial", logs.text())
        (path,) = self.traces.glob("*.json")
        trace = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual((trace["outcome"], trace["answer"]), ("failed", None))
        self.assertEqual(trace["error"], {"node": "generate", "class": "APITimeoutError"})
        self.assertNotIn(SECRET_URL, path.read_text(encoding="utf-8"))
        saver = self.runner.graph.checkpointer
        assert isinstance(saver, InMemorySaver)
        self.assertEqual(dict(saver.storage), {})


class StartupTests(unittest.TestCase):
    def test_create_app_compiles_the_graph_once_with_an_in_memory_saver(self) -> None:
        client = make_client()
        self.addCleanup(client.auth_dir.cleanup)  # type: ignore[attr-defined]
        runner = client.app.state.agent_runner  # type: ignore[attr-defined]
        self.assertIsInstance(runner, AgentRunner)
        self.assertIsInstance(runner.graph.checkpointer, InMemorySaver)
        assert runner.store is not None
        self.assertEqual(runner.store.directory, DEFAULT_AGENT_TRACES_DIR)

    def test_the_traces_directory_comes_from_the_environment(self) -> None:
        base = {"JWT_SECRET_KEY": "x" * 40, "ACCESS_TOKEN_EXPIRE_MINUTES": "15"}
        self.assertEqual(Settings.from_env(base).agent_traces_dir, DEFAULT_AGENT_TRACES_DIR)
        self.assertEqual(Settings.from_env({**base, "AGENT_TRACES_DIR": "/tmp/traces"}).agent_traces_dir, Path("/tmp/traces"))
        self.assertEqual(dataclasses.replace(Settings(), agent_traces_dir=Path("x")).agent_traces_dir, Path("x"))

    def test_the_default_traces_directory_is_git_ignored_data(self) -> None:
        self.assertEqual(DEFAULT_AGENT_TRACES_DIR.parent.name, "data")
        self.assertEqual(DEFAULT_AGENT_TRACES_DIR.parent.parent.name, "api")


class EventLoopTests(unittest.TestCase):
    def test_the_handler_is_not_a_coroutine(self) -> None:
        self.assertFalse(inspect.iscoroutinefunction(agent_router_module.ask_agent))


class KnowledgeStillWorksTests(unittest.TestCase):
    def test_knowledge_query_is_still_served_next_to_the_agent(self) -> None:
        client = make_client()
        self.addCleanup(client.auth_dir.cleanup)  # type: ignore[attr-defined]
        client.app.state.knowledge_query = lambda question: "respuesta"  # type: ignore[attr-defined]
        self.assertEqual(client.post("/knowledge/query", json={"question": "¿Cuánto cuesta?"}).json(), {"answer": "respuesta"})
        paths = set(client.app.openapi()["paths"])  # type: ignore[attr-defined]
        self.assertTrue({"/knowledge/query", "/agent/query"} <= paths)


if __name__ == "__main__":
    unittest.main()
