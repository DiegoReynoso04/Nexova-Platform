"""La tarea del análisis de RFPs (Hito 9): su nombre, sus límites y qué traduce. Sin Redis, base ni modelo.

El análisis en sí (`data/pipelines/rfp_intake`) se prueba en `tests/pipelines/test_rfp_*.py`.
"""

import inspect
import os
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

from task_queue import rfp
from task_queue.base import ReliableTask
from task_queue.config import BACKOFF_MAX_SECONDS, VISIBILITY_TIMEOUT_SECONDS
from task_queue.dead_letters import DeadLetterReason
from task_queue.errors import RetryableTaskError, is_retryable
from task_queue.names import RFP_INTAKE_TASK
from task_queue.redaction import describe_failure

from .test_reliable_task import ReliableTaskCase

TICKET = "0a6b4f5e-3c1d-4f55-9a53-6f0d9b1c7e10"


class AnalysisFailedError(Exception):
    def __init__(self, *, transient, retry_after=None):
        super().__init__("rfp analysis failed (cause=rate_limited, error=RateLimitError)")
        self.error_class, self.transient, self.retry_after = "RateLimitError", transient, retry_after


def fake_pipeline(process):
    """`rfp_intake.runner` de mentira: aquí solo importa cómo lo llama la tarea."""
    package, runner = types.ModuleType("rfp_intake"), types.ModuleType("rfp_intake.runner")
    package.__file__ = str(Path("data") / "pipelines" / "rfp_intake" / "__init__.py")
    runner.Analyser = types.SimpleNamespace(for_engine=lambda engine, directory: types.SimpleNamespace(process=process))
    runner.AnalysisFailedError = AnalysisFailedError
    return mock.patch.dict(sys.modules, {"rfp_intake": package, "rfp_intake.runner": runner})


class RfpTaskTests(unittest.TestCase):
    def setUp(self):
        from task_queue.celery_app import app
        import task_queue.tasks  # noqa: F401

        self.task = app.tasks[RFP_INTAKE_TASK]

    def test_registered_by_name_with_only_the_ticket(self):
        self.assertEqual(RFP_INTAKE_TASK, "task_queue.rfp_intake")
        self.assertIsInstance(self.task, ReliableTask)
        self.assertEqual(list(inspect.signature(self.task.run).parameters), ["ticket_id"])

    def test_its_limits_fit_in_the_visibility_timeout(self):
        self.assertEqual((self.task.soft_time_limit, self.task.time_limit), (240, 300))
        self.assertGreater(VISIBILITY_TIMEOUT_SECONDS, rfp.TIME_LIMIT_SECONDS + BACKOFF_MAX_SECONDS + 2)

    def test_the_worker_waits_for_it_when_stopping(self):
        compose = (Path(__file__).resolve().parents[3] / "docker-compose.yml").read_text(encoding="utf-8")
        self.assertIn(f"stop_grace_period: {rfp.TIME_LIMIT_SECONDS + 10}s", compose)


class TranslationTests(unittest.TestCase):
    def call(self, process):
        with fake_pipeline(process), mock.patch.object(rfp, "get_engine", lambda: None):
            return rfp.run_rfp_intake(TICKET, task_id="t", retries_left=True)

    def test_the_result_has_only_references(self):
        seen = {}

        def process(ticket_id, **kwargs):
            seen.update(kwargs, ticket_id=str(ticket_id))
            return "completed"

        self.assertEqual(self.call(process), {"ticket_id": TICKET, "outcome": "completed"})
        self.assertEqual(seen, {"ticket_id": TICKET, "task_id": "t", "retries_left": True})

    def test_a_transient_failure_is_retryable_with_its_wait(self):
        def process(*_args, **_kwargs):
            raise AnalysisFailedError(transient=True, retry_after=60)

        with self.assertRaises(RetryableTaskError) as caught:
            self.call(process)
        self.assertTrue(is_retryable(caught.exception))
        self.assertEqual(caught.exception.retry_after, 60)

    def test_a_permanent_failure_is_not(self):
        def process(*_args, **_kwargs):
            raise AnalysisFailedError(transient=False)

        with self.assertRaises(AnalysisFailedError) as caught:
            self.call(process)
        self.assertFalse(is_retryable(caught.exception))

    def test_the_uploads_folder_is_the_one_of_the_api(self):
        root = Path(__file__).resolve().parents[3]
        with mock.patch.dict(os.environ, {"RFP_UPLOAD_DIR": ""}):
            for init, expected in (
                (root / "data" / "pipelines" / "rfp_intake" / "__init__.py", root / "data" / "raw" / "rfp"),
                (Path(root.anchor) / "pipelines" / "rfp_intake" / "__init__.py", Path(root.anchor) / "data" / "raw" / "rfp"),
            ):
                package = types.ModuleType("rfp_intake")
                package.__file__ = str(init)
                with self.subTest(init=str(init)), mock.patch.dict(sys.modules, {"rfp_intake": package}):
                    self.assertEqual(rfp.upload_directory(), expected)

    def test_recovering_at_start_never_stops_the_worker(self):
        with mock.patch.object(rfp, "get_engine", side_effect=RuntimeError("postgresql://secreto")), self.assertLogs("task_queue", "WARNING") as logs:
            rfp.recover_stale_tickets()
        self.assertNotIn("secreto", "".join(logs.output))


class RetryAfterTests(ReliableTaskCase):
    def failing(self, retry_after):
        def body(_task):
            raise RetryableTaskError("RateLimitError", "cause=rate_limited", retry_after=retry_after)
        return self.task(body)

    def test_the_countdown_is_never_shorter_than_what_the_provider_asks(self):
        _, lines = self.run_task(self.failing(60))
        waits = [line for line in lines if "status=retry" in line]
        self.assertEqual(len(waits), 3)
        self.assertTrue(all("countdown_s=60" in line for line in waits), waits)
        self.assertEqual([letter.reason for letter in self.letters], [DeadLetterReason.RETRIES_EXHAUSTED])

    def test_without_it_the_usual_backoff_applies(self):
        _, lines = self.run_task(self.failing(None))
        self.assertIn(f"countdown_s={self.countdowns[0][1]:.2f}", next(line for line in lines if "status=retry" in line))

    def test_the_model_key_is_redacted(self):
        environ = {"LLM_API_KEY": "sk-muy-secreta", "LLM_BASE_URL": "https://gateway.secreto.example/v1"}
        _, message = describe_failure(RuntimeError("401 for sk-muy-secreta"), environ)
        self.assertNotIn("sk-muy-secreta", message)


if __name__ == "__main__":
    unittest.main()
