"""`POST /knowledge/query` (Hito 7, RAG; SPECS Parte K) con `query()` simulada.

Ningún test llama al proveedor ni a Qdrant: `app.state.knowledge_query` se sustituye por una
función de test. Los errores que lanza son los reales del SDK de OpenAI, de qdrant-client y de
`data/pipelines/knowledge_*.py` (en la ruta de la suite: ver tests/__init__.py).
"""

import ast
import inspect
import threading
import unittest
import unittest.mock
from collections.abc import Callable

import httpx
import knowledge_index
import knowledge_rag
import openai
from qdrant_client.http.exceptions import ResponseHandlingException

from app.modules.knowledge import router as knowledge_router_module
from app.modules.knowledge.schemas import QUESTION_MAX_LENGTH

from .support import APP_DIR, capture_logs, make_client

URL = "/knowledge/query"
ANSWER = "Un programa de formación de 8 semanas cuesta 9.500 USD.\n\nFuentes:\n- Modelo de Tarifas › Formación"
# Texto que nunca debe salir en una respuesta de error ni en el log.
SECRET_URL = "https://llm.invalid/v1/embeddings?key=sk-no-es-real"
MODEL = "proveedor/modelo-secreto"


def _request() -> httpx.Request:
    return httpx.Request("POST", SECRET_URL)


def _response(status: int) -> httpx.Response:
    return httpx.Response(status, request=_request(), text=f"{MODEL} {SECRET_URL}")


# causa → (excepción que lanza `query`, code del 503)
FAILURES: dict[str, tuple[Callable[[], BaseException], str]] = {
    "config": (lambda: knowledge_index.KnowledgeConfigError(f"falta LLM_API_KEY ({SECRET_URL})"), "knowledge_not_configured"),
    "qdrant_down": (lambda: ResponseHandlingException(httpx.ConnectError(SECRET_URL)), "knowledge_unavailable"),
    "qdrant_timeout": (lambda: ResponseHandlingException(httpx.ReadTimeout(SECRET_URL)), "knowledge_timeout"),
    "provider_timeout": (lambda: openai.APITimeoutError(request=_request()), "knowledge_timeout"),
    "provider_rate_limit": (lambda: openai.RateLimitError(f"429 {MODEL}", response=_response(429), body=None), "knowledge_rate_limited"),
    "provider_error": (lambda: openai.InternalServerError(f"500 {MODEL}", response=_response(500), body=None), "knowledge_unavailable"),
    "provider_unreachable": (lambda: openai.APIConnectionError(request=_request()), "knowledge_unavailable"),
    "generation": (lambda: knowledge_rag.GenerationError(f"respuesta vacía de {MODEL}"), "knowledge_generation_failed"),
    "unexpected": (lambda: RuntimeError(f"fallo inesperado {SECRET_URL}"), "knowledge_unavailable"),
}


class KnowledgeCase(unittest.TestCase):
    def setUp(self) -> None:
        self.client = make_client()
        self.addCleanup(self.client.auth_dir.cleanup)  # type: ignore[attr-defined]
        self.questions: list[str] = []
        self.use(lambda question: ANSWER)

    def use(self, query: Callable[[str], str]) -> None:
        def recording(question: str) -> str:
            self.questions.append(question)
            return query(question)

        self.client.app.state.knowledge_query = recording  # type: ignore[attr-defined]

    def raising(self, make_error: Callable[[], BaseException]) -> None:
        def query(question: str) -> str:
            raise make_error()

        self.use(query)

    def ask(self, body: object) -> httpx.Response:
        return self.client.post(URL, json=body)


class AnswerTests(KnowledgeCase):
    def test_200_returns_only_the_answer(self) -> None:
        response = self.ask({"question": "¿Cuánto cuesta un programa de formación de 8 semanas?"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {"answer": ANSWER})
        self.assertEqual(set(response.json()), {"answer"})

    def test_the_question_reaches_query_without_surrounding_spaces(self) -> None:
        self.ask({"question": "   ¿Qué pasa si la terna no me convence?  \n"})
        self.assertEqual(self.questions, ["¿Qué pasa si la terna no me convence?"])

    def test_the_answer_is_never_stored_by_caches(self) -> None:
        self.assertEqual(self.ask({"question": "¿Cuánto tarda una búsqueda?"}).headers["Cache-Control"], "no-store")

    def test_the_question_at_the_maximum_length_is_accepted(self) -> None:
        self.assertEqual(self.ask({"question": "a" * QUESTION_MAX_LENGTH}).status_code, 200)


class AuthenticationTests(KnowledgeCase):
    def test_401_without_token_and_query_is_not_called(self) -> None:
        del self.client.headers["Authorization"]
        response = self.ask({"question": "¿Cuánto cuesta?"})
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.headers["WWW-Authenticate"], "Bearer")
        self.assertEqual(response.json()["code"], "not_authenticated")
        self.assertEqual(self.questions, [])

    def test_401_with_an_invalid_token(self) -> None:
        self.client.headers["Authorization"] = "Bearer no-es-un-jwt"
        self.assertEqual(self.ask({"question": "¿Cuánto cuesta?"}).status_code, 401)

    def test_401_wins_over_an_invalid_body(self) -> None:
        del self.client.headers["Authorization"]
        self.assertEqual(self.ask({}).status_code, 401)


class ValidationTests(KnowledgeCase):
    INVALID: dict[str, object] = {
        "empty body": {},
        "empty question": {"question": ""},
        "only spaces": {"question": "   \n\t "},
        "too long": {"question": "a" * (QUESTION_MAX_LENGTH + 1)},
        "not a string": {"question": 42},
        "null": {"question": None},
        "extra field": {"question": "¿Cuánto cuesta?", "top_k": 50},
        "not an object": ["¿Cuánto cuesta?"],
    }

    def test_422_for_each_invalid_body_and_query_is_not_called(self) -> None:
        for name, body in self.INVALID.items():
            with self.subTest(name):
                response = self.ask(body)
                self.assertEqual(response.status_code, 422, response.text)
                self.assertEqual(response.json()["code"], "validation_error")
        self.assertEqual(self.questions, [])

    def test_422_without_body_at_all(self) -> None:
        self.assertEqual(self.client.post(URL).status_code, 422)

    def test_the_422_never_echoes_the_question(self) -> None:
        question = "pregunta-larguísima-" + "x" * QUESTION_MAX_LENGTH
        self.assertNotIn(question, self.ask({"question": question}).text)


class FailureTests(KnowledgeCase):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(capture_logs())  # sin esto, cada 503 imprimiría su línea en la salida de la suite

    def test_each_failure_is_a_503_with_its_code_and_a_spanish_message(self) -> None:
        for name, (make_error, code) in FAILURES.items():
            with self.subTest(name):
                self.raising(make_error)
                response = self.ask({"question": "¿Cuánto cuesta?"})
                self.assertEqual(response.status_code, 503, response.text)
                body = response.json()
                self.assertEqual(set(body), {"detail", "code"})
                self.assertEqual(body["code"], code)
                self.assertTrue(body["detail"].endswith("."))
                self.assertNotIn("answer", body)
                self.assertEqual(response.headers["Cache-Control"], "no-store")

    def test_the_503_never_carries_internal_details(self) -> None:
        for name, (make_error, _) in FAILURES.items():
            with self.subTest(name):
                self.raising(make_error)
                text = self.ask({"question": "¿Cuánto cuesta?"}).text
                for leak in (SECRET_URL, "llm.invalid", MODEL, "sk-no-es-real", "Traceback", "openai", "qdrant",
                             "Error", "http://", "https://", "6333"):
                    self.assertNotIn(leak, text)

    def test_rate_limit_tells_the_client_when_to_retry(self) -> None:
        self.raising(FAILURES["provider_rate_limit"][0])
        response = self.ask({"question": "¿Cuánto cuesta?"})
        self.assertEqual(response.headers["Retry-After"], "60")
        self.raising(FAILURES["provider_error"][0])
        self.assertNotIn("Retry-After", self.ask({"question": "¿Cuánto cuesta?"}).headers)

    def test_an_empty_answer_never_becomes_a_200(self) -> None:
        self.raising(lambda: knowledge_rag.GenerationError("el modelo devolvió una respuesta vacía"))
        response = self.ask({"question": "¿Cuánto cuesta?"})
        self.assertEqual(response.status_code, 503)

    def test_each_failure_is_logged_by_core_errors_without_its_message_or_the_question(self) -> None:
        for name, (make_error, _) in FAILURES.items():
            with self.subTest(name), capture_logs() as logs:
                error = make_error()
                self.raising(lambda error=error: error)
                self.ask({"question": "¿Pregunta-confidencial?"})
                records = [record for record in logs.records if record.name == "nexova.api"]
                self.assertEqual(len(records), 1)
                self.assertEqual(records[0].pathname.replace("\\", "/").rsplit("/", 2)[-2:], ["core", "errors.py"])
                message = logs.text()
                self.assertIn("knowledge query failed", message)
                self.assertIn(type(error).__name__, message)
                for leak in (SECRET_URL, "llm.invalid", MODEL, "Pregunta-confidencial"):
                    self.assertNotIn(leak, message)

    def test_the_log_carries_the_provider_http_status(self) -> None:
        self.raising(FAILURES["provider_rate_limit"][0])
        with capture_logs() as logs:
            self.ask({"question": "¿Cuánto cuesta?"})
        self.assertIn("reason=rate_limited error=RateLimitError http_status=429", logs.text())


class ConfigurationTests(unittest.TestCase):
    def test_the_api_starts_without_the_rag_variables_and_the_route_answers_503(self) -> None:
        # Sin LLM_* en el entorno de la suite: la app real (`rag_query`) importa knowledge_rag en la
        # primera consulta y `llm_settings()` falla con KnowledgeConfigError antes de llamar a nadie.
        client = make_client()
        self.addCleanup(client.auth_dir.cleanup)  # type: ignore[attr-defined]
        self.enterContext(capture_logs())
        with unittest.mock.patch.dict("os.environ", {}, clear=False) as environ:
            for name in (*knowledge_index.LLM_VARIABLES, "QDRANT_URL"):
                environ.pop(name, None)
            response = client.post(URL, json={"question": "¿Cuánto cuesta?"})
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["code"], "knowledge_not_configured")


class EventLoopTests(KnowledgeCase):
    def test_the_handler_is_not_a_coroutine(self) -> None:
        # Una `async def` que llamase a `query()` (síncrona, segundos) bloquearía el bucle de eventos.
        self.assertFalse(inspect.iscoroutinefunction(knowledge_router_module.ask_knowledge_base))

    def test_a_slow_query_does_not_block_other_requests(self) -> None:
        started, release = threading.Event(), threading.Event()

        def slow_query(question: str) -> str:
            started.set()
            release.wait(timeout=10)  # si /health no respondiera, el test fallaría en 10 s, no colgaría
            return ANSWER

        self.use(slow_query)
        results: dict[str, httpx.Response] = {}
        with self.client:  # un solo portal: un único bucle de eventos para las dos peticiones
            worker = threading.Thread(target=lambda: results.update(slow=self.ask({"question": "¿Lenta?"})))
            worker.start()
            self.assertTrue(started.wait(timeout=10))
            health = self.client.get("/health")
            health_answered_while_slow = not release.is_set()
            release.set()
            worker.join(timeout=10)
        self.assertEqual(health.status_code, 200)
        self.assertTrue(health_answered_while_slow)
        self.assertEqual(results["slow"].status_code, 200)


class ArchitectureTests(unittest.TestCase):
    def test_only_the_service_imports_the_rag_and_nothing_imports_the_sdks(self) -> None:
        for path in APP_DIR.rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                names = [alias.name for alias in node.names] if isinstance(node, ast.Import) else (
                    [node.module] if isinstance(node, ast.ImportFrom) and node.module else [])
                for name in names:
                    relative = path.relative_to(APP_DIR).as_posix()
                    with self.subTest(file=relative, module=name):
                        self.assertNotIn(name.split(".")[0], {"openai", "qdrant_client"})
                        if name.split(".")[0] in {"knowledge_rag", "knowledge_index"}:
                            self.assertEqual(relative, "modules/knowledge/service.py")

    def test_the_router_has_no_retrieval_or_generation_logic(self) -> None:
        source = inspect.getsource(knowledge_router_module)
        for word in ("retrieve", "embed", "generate_answer", "chat.completions", "search", "score"):
            self.assertNotIn(word, source.split('"""', 2)[2])


if __name__ == "__main__":
    unittest.main()
