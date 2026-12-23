"""El trace de una corrida: el de la Parte 1, con el departamento, la iteración y qué dijo cada evaluador.

Igual que aquel, sin contenido: ni borradores, ni feedback, ni prompts.
"""

from __future__ import annotations

import time
from typing import Any

from nexova_shared.rfp import DepartmentId
from rfp_intake.errors import failure_cause
from rfp_intake.tracing import TraceRecorder

from .graph import ASSIGN
from .section_graph import EVALUATORS, MERGE_EVALUATION, RETRIEVE_POLICIES, Node, NodeWrapper


class ResponseTraceRecorder(TraceRecorder):
    def for_section(self, department_id: DepartmentId) -> NodeWrapper:
        return lambda name, node: self._traced(name, node, department_id)

    def wrap(self, name: str, node: Node) -> Node:
        return self._traced(name, node, None)

    def _traced(self, name: str, node: Node, department_id: DepartmentId | None) -> Node:
        def traced(state: Any) -> dict:
            entry: dict[str, Any] = {"name": name, "started_ms": self._elapsed_ms(), "duration_ms": 0, "ok": False}
            if department_id is not None:
                entry["department"] = department_id.value
                if name != RETRIEVE_POLICIES:  # el generador escribe la iteración siguiente; los demás leen la suya
                    entry["iteration"] = state.get("iteration", 0) + (0 if name in (*EVALUATORS, MERGE_EVALUATION) else 1)
            with self._lock:
                self._nodes.append(entry)  # al empezar: el orden del trace es el de arranque
            started = time.monotonic()
            try:
                update = node(state)
            except BaseException as error:
                self._failed(entry, error)
                raise
            finally:
                entry["duration_ms"] = round((time.monotonic() - started) * 1000)
            entry["ok"] = True
            self._annotate(entry, name, update)
            return update

        return traced

    def _failed(self, entry: dict[str, Any], error: BaseException) -> None:
        entry["error_class"], entry["error_cause"] = type(error).__name__, failure_cause(error).value
        with self._lock:
            self._errors[type(error).__name__] += 1

    def _annotate(self, entry: dict[str, Any], name: str, update: dict) -> None:
        if name == ASSIGN:
            self._departments = [order.department_id.value for order in update["pending"]]
        elif name in EVALUATORS:
            entry["pass"] = update[name].passed
        elif name == MERGE_EVALUATION:
            entry["pass"], entry["section_status"] = update["evaluation"].overall_pass, update["section_status"].value
        elif name == RETRIEVE_POLICIES:
            entry["excerpts"] = len(update["excerpts"])
            if update["policies_error"]:
                entry["skipped_because"] = update["policies_error"]
        for result in update.get("results", []):
            if result.error is not None:  # la sección falló sin parar a las demás
                entry["ok"] = False
                entry["error_class"], entry["error_cause"] = type(result.error).__name__, failure_cause(result.error).value
