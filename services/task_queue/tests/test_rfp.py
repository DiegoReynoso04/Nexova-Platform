"""Las tareas de RFPs (Hito 9): su nombre, sus límites y qué traducen. Sin Redis, base ni modelo.

Los pipelines (`data/pipelines/rfp_intake` y `rfp_response`) se prueban en `tests/pipelines/test_rfp_*.py`.
"""

import inspect
import os
import sys
import types
import unittest
from pathlib import Path
from unittest import mock
from uuid import UUID

from task_queue import rfp
from task_queue.base import ReliableTask
from task_queue.config import BACKOFF_MAX_SECONDS, VISIBILITY_TIMEOUT_SECONDS
from task_queue.dead_letters import DeadLetterReason
from task_queue.errors import RetryableTaskError, is_retryable
from task_queue.names import RFP_INTAKE_TASK, RFP_RESPONSE_TASK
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

        self.task, self.response = app.tasks[RFP_INTAKE_TASK], app.tasks[RFP_RESPONSE_TASK]

    def test_registered_by_name_with_only_the_ticket(self):
        self.assertEqual((RFP_INTAKE_TASK, RFP_RESPONSE_TASK), ("task_queue.rfp_intake", "task_queue.rfp_response"))
        for task in (self.task, self.response):
            self.assertIsInstance(task, ReliableTask)
            self.assertEqual(list(inspect.signature(task.run).parameters), ["ticket_id"])

    def test_its_limits_fit_in_the_visibility_timeout(self):
        self.assertEqual((self.task.soft_time_limit, self.task.time_limit), (240, 300))
        response = self.response
        self.assertEqual((response.soft_time_limit, response.time_limit), (360, 420))
        self.assertGreater(VISIBILITY_TIMEOUT_SECONDS, rfp.RESPONSE_TIME_LIMIT_SECONDS + BACKOFF_MAX_SECONDS + 2)
        self.assertGreater(rfp.RESPONSE_TIME_LIMIT_SECONDS, rfp.TIME_LIMIT_SECONDS)

    def test_the_worker_waits_for_it_when_stopping(self):
        compose = (Path(__file__).resolve().parents[3] / "docker-compose.yml").read_text(encoding="utf-8")
        self.assertIn(f"stop_grace_period: {rfp.RESPONSE_TIME_LIMIT_SECONDS + 10}s", compose)


class TranslationTests(unittest.TestCase):
    def call(self, process):
        self.launched = []
        with (fake_pipeline(process), mock.patch.object(rfp, "get_engine", lambda: None),
              mock.patch.object(rfp, "launch_rfp_response", lambda ticket: self.launched.append(str(ticket)))):
            return rfp.run_rfp_intake(TICKET, task_id="t", retries_left=True)

    def test_the_result_has_only_references(self):
        seen = {}

        def process(ticket_id, **kwargs):
            seen.update(kwargs, ticket_id=str(ticket_id))
            return "completed"

        self.assertEqual(self.call(process), {"ticket_id": TICKET, "outcome": "completed"})
        self.assertEqual(seen, {"ticket_id": TICKET, "task_id": "t", "retries_left": True})
        self.assertEqual(self.launched, [TICKET])

    def test_a_failed_analysis_launches_nothing(self):
        def process(*_args, **_kwargs):
            raise AnalysisFailedError(transient=False)

        with self.assertRaises(AnalysisFailedError):
            self.call(process)
        self.assertEqual(self.launched, [])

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


class ResponseTaskTests(unittest.TestCase):
    """La tarea de la Parte 2 y su lanzamiento, con el almacén y el pipeline de mentira."""

    def pipeline(self, **modules):
        fakes = {"rfp_response": types.ModuleType("rfp_response")}
        for name, contents in modules.items():
            fakes[f"rfp_response.{name}"] = module = types.ModuleType(f"rfp_response.{name}")
            vars(module).update(contents)
        return mock.patch.dict(sys.modules, fakes)

    def launch(self, *, queued=True, publish=None):
        failed, publish = [], publish or mock.Mock()
        store = types.SimpleNamespace(is_queued=lambda _ticket: queued, launch_failed=lambda ticket, error: failed.append((str(ticket), error)))
        with (self.pipeline(store={"ResponseStore": lambda _engine: store}), mock.patch.object(rfp, "get_engine", lambda: None),
              mock.patch.object(rfp, "_publish_response", publish)):
            rfp.launch_rfp_response(UUID(TICKET))
        return publish, failed

    def test_a_waiting_ticket_is_published_once(self):
        publish, failed = self.launch()
        publish.assert_called_once_with(UUID(TICKET))
        self.assertEqual(failed, [])

    def test_a_ticket_that_is_not_waiting_is_not(self):
        self.launch(queued=False)[0].assert_not_called()

    def test_a_queue_that_is_down_becomes_a_visible_failure_of_the_ticket(self):
        with self.assertLogs("task_queue", "WARNING") as logs:
            _, failed = self.launch(publish=mock.Mock(side_effect=ConnectionError("redis://:secreto@redis")))
        self.assertEqual(failed, [(TICKET, "ConnectionError")])
        self.assertNotIn("secreto", "".join(logs.output))

    def test_a_database_that_is_down_does_not_break_the_finished_analysis(self):
        with (self.pipeline(store={"ResponseStore": mock.Mock(return_value=mock.Mock(is_queued=mock.Mock(side_effect=OSError("secreto"))))}),
              mock.patch.object(rfp, "get_engine", lambda: None), self.assertLogs("task_queue", "WARNING") as logs):
            rfp.launch_rfp_response(UUID(TICKET))
        self.assertNotIn("secreto", "".join(logs.output))

    def test_the_message_has_only_the_ticket(self):
        from task_queue.celery_app import app

        with mock.patch.object(app, "send_task") as send:
            rfp._publish_response(UUID(TICKET))
        send.assert_called_once_with(RFP_RESPONSE_TASK, kwargs={"ticket_id": TICKET})

    def run_response(self, process):
        responder = types.SimpleNamespace(for_engine=lambda _engine: types.SimpleNamespace(process=process))
        with (self.pipeline(runner={"Responder": responder, "ResponseFailedError": AnalysisFailedError}),
              mock.patch.object(rfp, "get_engine", lambda: None)):
            return rfp.run_rfp_response(TICKET, task_id="t", retries_left=True)

    def test_the_response_is_translated_like_the_analysis(self):
        self.assertEqual(self.run_response(lambda *_args, **_kwargs: "completed"), {"ticket_id": TICKET, "outcome": "completed"})
        for transient, expected in ((True, RetryableTaskError), (False, AnalysisFailedError)):
            with self.subTest(transient=transient), self.assertRaises(expected):
                self.run_response(mock.Mock(side_effect=AnalysisFailedError(transient=transient)))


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
