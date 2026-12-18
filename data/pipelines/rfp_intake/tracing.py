"""El trace de una corrida: qué nodos corrieron y en qué orden, cuánto tardaron, cuántas llamadas al modelo hubo y qué falló.

Sin contenido: ni el texto de la RFP, ni prompts, ni respuestas, ni mensajes de excepción. De un
error, su clase y su causa. Los workers corren en hilos a la vez: de ahí el cerrojo.
"""

from __future__ import annotations

import threading
import time
from collections import Counter
from typing import Any

from .errors import failure_cause
from .graph import ORCHESTRATE, Node
from .llm import Model, ModelRequest

TRACE_VERSION = 1


class TraceRecorder:
    """Envuelve los nodos del grafo (`wrap`) y el modelo (`counted`) de **una** corrida."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._started = time.monotonic()
        self._nodes: list[dict[str, Any]] = []
        self._calls: Counter[str] = Counter()
        self._errors: Counter[str] = Counter()
        self._departments: list[str] = []

    def _elapsed_ms(self) -> int:
        return round((time.monotonic() - self._started) * 1000)

    def wrap(self, name: str, node: Node) -> Node:
        def traced(state: Any) -> dict:
            entry: dict[str, Any] = {"name": name, "started_ms": self._elapsed_ms(), "duration_ms": 0, "ok": False}
            with self._lock:
                self._nodes.append(entry)  # al empezar: el orden del trace es el de arranque
            started = time.monotonic()
            try:
                update = node(state)
            except BaseException as error:
                entry["error_class"], entry["error_cause"] = type(error).__name__, failure_cause(error).value
                with self._lock:
                    self._errors[type(error).__name__] += 1
                raise
            finally:
                entry["duration_ms"] = round((time.monotonic() - started) * 1000)
            entry["ok"] = True
            if name == ORCHESTRATE:
                self._departments = [assignment.department_id.value for assignment in update["assignments"]]
            return update

        return traced

    def counted(self, model: Model) -> Model:
        def call(request: ModelRequest) -> str:
            with self._lock:
                self._calls[request.agent] += 1
            return model(request)

        return call

    def document(self) -> dict[str, Any]:
        with self._lock:
            return {
                "version": TRACE_VERSION,
                "total_ms": self._elapsed_ms(),
                "nodes": [dict(node) for node in self._nodes],
                "departments": list(self._departments),
                "llm_calls": sum(self._calls.values()),
                "llm_calls_by_agent": dict(self._calls),
                "errors": dict(self._errors),
            }
