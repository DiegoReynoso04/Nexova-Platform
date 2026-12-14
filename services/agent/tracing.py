"""Trace propio de cada corrida (sin LangSmith): un JSON por `run_id`, consultable desde la CLI.

- `TraceRecorder` registra, por cada nodo y en orden: nombre, inicio, duración, resultado y error.
  Lo recibe cada nodo por el `config` de la corrida (`configurable[TRACE_KEY]`), a través del
  envoltorio `trace_node` que `build_graph(wrap=…)` pone a cada nodo. Sin registrador (quien llame
  al grafo directamente), el envoltorio no hace nada.
- La **ruta elegida** de un nodo es el nodo que se ejecutó después (o `__end__`): se observa, no se
  recalcula.
- Lo que nunca entra: el texto de los chunks (solo `source_document`, `section` y `score`), el
  mensaje de una excepción (solo su clase: puede llevar la URL del proveedor o de Qdrant), claves ni URLs.
- La pregunta sí entra (la necesitan los evals), cortada a `QUESTION_MAX_LENGTH`.
- **Versión 2:** añade `checkpoints`, los del hilo de la corrida leídos con `get_state_history` antes
  de borrarlo (`checkpoint_summary`), del más antiguo al más reciente. La versión 1 (sin esa clave)
  se sigue leyendo; una versión desconocida no (`TraceVersionError`).
- **Versión 3** (Parte 2, herramientas fuera del RAG): añade `sources_used` (las fuentes que se
  consultaron, en orden: `incidents`/`inventory` por su nodo de tool y `knowledge` por `retrieve`) y
  `route` (la decisión validada del enrutador: fuentes, argumentos, fallback y su motivo, y lo
  descartado; nunca el texto del modelo). El resultado de `route_question` es esa decisión, y el de
  cada nodo de tool, su entrada, un resumen de su salida (ids y estados o stock; nunca la
  `description` de una incidencia), la causa y la clase del error; la duración es la del nodo. Las
  versiones 1 y 2 se siguen leyendo; `sources_of` deduce sus fuentes del `path`.
- `TraceStore` escribe cada trace de forma atómica y conserva como mucho `max_files` (por defecto
  500): al guardar uno nuevo, borra los más antiguos.
"""

import json
import logging
import os
import time
import uuid
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# El tipo que langgraph exige para el parámetro `config` de un nodo (avisa con cualquier otro).
from langchain_core.runnables import RunnableConfig

from agent.state import QUESTION_MAX_LENGTH

logger = logging.getLogger("nexova.agent")

TRACE_KEY = "nexova_trace"
TRACE_VERSION = 3
READABLE_TRACE_VERSIONS = (1, 2, 3)
END = "__end__"
DEFAULT_MAX_TRACES = 500
# El nodo que consulta cada fuente: lo que `sources_used` cuenta, en el orden del `path`.
SOURCE_NODES = {"lookup_incidents": "incidents", "lookup_inventory": "inventory", "retrieve": "knowledge"}


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def rag_settings() -> dict[str, Any]:
    """Modelo de generación, umbral y `top_k` con los que corrió el RAG. `None` si no se pueden leer."""
    settings: dict[str, Any] = {"generation_model": os.environ.get("GENERATION_MODEL", "").strip() or None,
                                "min_score": None, "top_k": None}
    try:
        import knowledge_rag  # noqa: PLC0415 (en tiempo de ejecución, nunca al compilar)
    except Exception:  # noqa: BLE001 (sin configuración del RAG, el trace se guarda igual)
        return settings
    settings["min_score"] = getattr(knowledge_rag, "RAG_MIN_SCORE", None)
    settings["top_k"] = getattr(knowledge_rag, "RAG_TOP_K", None)
    return settings


def tool_summary(result: Mapping[str, Any]) -> dict[str, Any]:
    """Lo que el trace guarda de una llamada a una tool: la entrada, ids y estados (o stock), la causa
    y la clase del error. Nunca la `description` de una incidencia (los lectores ni la leen)."""
    output = result.get("output")
    summary: dict[str, Any] = {"tool": result["tool"], "input": result.get("input"), "output": None,
                               "cause": result.get("cause"), "error_class": result.get("error_class")}
    if output is not None:
        if result["tool"] == "incidents":
            records = [{"id": record["id"], "status": record["status"]} for record in output["incidents"]]
            summary["output"] = {"found": output["found"], "total": output["total"], "incidents": records}
        else:
            records = [{"id": record["id"], "sku": record["sku"], "current_stock": record["current_stock"]}
                       for record in output["products"]]
            summary["output"] = {"found": output["found"], "total": output["total"], "products": records}
    return summary


def summarize(node: str, state: Mapping[str, Any], update: Mapping[str, Any]) -> dict[str, Any]:
    """Lo que el trace guarda del resultado de un nodo: conteos, fuentes y respuesta; nunca textos de chunks."""
    summary: dict[str, Any] = {}
    if update.get("route") is not None:
        summary["route"] = dict(update["route"])
    if update.get("tool_result") is not None:
        summary["tool"] = tool_summary(update["tool_result"])
    if "question" in update:
        summary["question_length"] = len(update["question"] or "")
    if "error" in update and update["error"]:
        summary["error"] = update["error"]
    if "chunks" in update:
        chunks = update["chunks"] or []
        summary["chunks"] = len(chunks)
        summary["sources"] = [
            {"source_document": chunk["source_document"], "section": chunk["section"], "score": round(float(chunk["score"]), 4)}
            for chunk in chunks
        ]
    if "answer" in update:
        answer = update["answer"]
        summary["answer_length"] = len(answer) if answer else 0
        summary["answer"] = answer
    if "outcome" in update:
        summary["outcome"] = update["outcome"]
        if update["outcome"] == "invalid_question":
            summary["error"] = state.get("error")
    return summary


def sources_of(trace: Mapping[str, Any]) -> list[str]:
    """`sources_used` del trace; en uno de versión 1 o 2 (sin esa clave), deducidas de su `path`."""
    if trace.get("sources_used") is not None:
        return list(trace["sources_used"])
    return [SOURCE_NODES[node] for node in trace.get("path", []) if node in SOURCE_NODES]


class TraceVersionError(ValueError):
    """Un trace con una `trace_version` que esta versión del agente no sabe leer."""


def checkpoint_summary(snapshots: Iterable[Any]) -> list[dict[str, Any]]:
    """Los checkpoints de un hilo (los `StateSnapshot` de `get_state_history`), del más antiguo al más reciente.

    De cada uno: `checkpoint_id`, `step` (`metadata.step`), `source` (`input` el de la entrada, `loop`
    el resto), `written_by` y `next`. langgraph 1.3 ya no guarda en la metadata qué nodo escribió un
    checkpoint: es el que el checkpoint anterior tenía como siguiente (`__start__` en el paso 0; nadie
    en el de la entrada). Ni el estado ni sus valores: eso ya está, resumido, en `nodes`.
    """
    ordered = sorted(snapshots, key=lambda snapshot: (snapshot.metadata or {}).get("step", -1))
    summary: list[dict[str, Any]] = []
    previous_next: tuple[str, ...] | None = None
    for snapshot in ordered:
        metadata = snapshot.metadata or {}
        summary.append({
            "checkpoint_id": snapshot.config["configurable"]["checkpoint_id"],
            "step": metadata.get("step"),
            "source": metadata.get("source"),
            "written_by": ", ".join(previous_next) if previous_next else None,
            "next": list(snapshot.next),
        })
        previous_next = tuple(snapshot.next)
    return summary


@dataclass
class TraceRecorder:
    run_id: str
    question: str
    clock: Callable[[], float] = time.perf_counter
    created_at: str = field(default_factory=_now)
    nodes: list[dict[str, Any]] = field(default_factory=list)
    _started: float = field(default=0.0, init=False)

    def __post_init__(self) -> None:
        self._started = self.clock()

    def _enter(self, node: str) -> dict[str, Any]:
        if self.nodes and self.nodes[-1]["route"] is None and self.nodes[-1]["error"] is None:
            self.nodes[-1]["route"] = node
        entry: dict[str, Any] = {"node": node, "started_at": _now(), "duration_ms": None, "route": None,
                                 "result": None, "error": None}
        self.nodes.append(entry)
        return entry

    def run_node(self, node: str, function: Callable[[Any], dict], state: Mapping[str, Any]) -> dict:
        entry = self._enter(node)
        started = self.clock()
        try:
            update = function(state)
        except Exception as error:
            entry["duration_ms"] = round((self.clock() - started) * 1000, 1)
            entry["error"] = type(error).__name__
            raise
        entry["duration_ms"] = round((self.clock() - started) * 1000, 1)
        entry["result"] = summarize(node, state, update)
        return update

    def document(self, final_state: Mapping[str, Any] | None, error: BaseException | None,
                 settings: Mapping[str, Any], checkpoints: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        """El JSON de la corrida. Con `error`, la corrida falló: sin respuesta, y el nodo que falló.

        `checkpoints` es `checkpoint_summary` del hilo; `None` si la corrida no tenía checkpointer o no
        se pudo leer."""
        if error is None and self.nodes and self.nodes[-1]["route"] is None:
            self.nodes[-1]["route"] = END
        failed = next((entry["node"] for entry in self.nodes if entry["error"]), None)
        state = final_state or {}
        question = state.get("question", self.question)
        path = [entry["node"] for entry in self.nodes]
        route = next((entry["result"]["route"] for entry in self.nodes
                      if entry["node"] == "route_question" and entry["result"] and "route" in entry["result"]), None)
        return {
            "trace_version": TRACE_VERSION,
            "run_id": self.run_id,
            "created_at": self.created_at,
            "question": (question or "")[:QUESTION_MAX_LENGTH],
            "question_length": len(question or ""),
            "generation_model": settings.get("generation_model"),
            "min_score": settings.get("min_score"),
            "top_k": settings.get("top_k"),
            "outcome": "failed" if error is not None else state.get("outcome"),
            "answer": None if error is not None else state.get("answer"),
            "error": None if error is None else {"node": failed, "class": type(error).__name__},
            "duration_ms": round((self.clock() - self._started) * 1000, 1),
            "sources_used": [SOURCE_NODES[node] for node in path if node in SOURCE_NODES],
            "route": route,
            "path": path,
            "nodes": self.nodes,
            "checkpoints": checkpoints,
        }


def trace_node(name: str, function: Callable[[Any], dict]) -> Callable[..., dict]:
    """Envoltorio de `build_graph(wrap=…)`: mide el nodo si la corrida lleva un `TraceRecorder`."""

    def traced(state: Any, config: RunnableConfig) -> dict:
        recorder = ((config or {}).get("configurable") or {}).get(TRACE_KEY)
        if not isinstance(recorder, TraceRecorder):
            return function(state)
        return recorder.run_node(name, function, state)

    traced.__name__ = name
    return traced


def _valid_run_id(run_id: str) -> str:
    """Un `run_id` es un UUID: nunca una ruta (`../`) ni otra cosa."""
    return str(uuid.UUID(run_id))


@dataclass(frozen=True)
class TraceStore:
    directory: Path
    max_files: int = DEFAULT_MAX_TRACES

    def path(self, run_id: str) -> Path:
        return self.directory / f"{_valid_run_id(run_id)}.json"

    def save(self, trace: Mapping[str, Any]) -> Path:
        """Escritura atómica (temporal + `os.replace`) y retención de `max_files`."""
        self.directory.mkdir(parents=True, exist_ok=True)
        target = self.path(str(trace["run_id"]))
        temporary = target.with_name(f".{target.name}.tmp")
        temporary.write_text(json.dumps(trace, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, target)
        self.prune()
        return target

    def prune(self) -> list[Path]:
        traces = sorted(self.directory.glob("*.json"), key=lambda path: (path.stat().st_mtime_ns, path.name))
        removed = traces[: max(0, len(traces) - self.max_files)]
        for path in removed:
            path.unlink(missing_ok=True)
        return removed

    def load(self, run_id: str) -> dict[str, Any]:
        return readable(json.loads(self.path(run_id).read_text(encoding="utf-8")))

    def latest(self, limit: int = 20) -> list[dict[str, Any]]:
        """Los `limit` traces más recientes que se saben leer (uno de versión desconocida se salta)."""
        traces = sorted(self.directory.glob("*.json"), key=lambda path: path.stat().st_mtime_ns, reverse=True)
        found: list[dict[str, Any]] = []
        for path in traces:
            if len(found) == limit:
                break
            try:
                found.append(readable(json.loads(path.read_text(encoding="utf-8"))))
            except TraceVersionError:
                continue
        return found


def readable(trace: dict[str, Any]) -> dict[str, Any]:
    """El trace tal cual si su versión se sabe leer (1, 2 o 3); si no, `TraceVersionError`."""
    version = trace.get("trace_version")
    if version not in READABLE_TRACE_VERSIONS:
        raise TraceVersionError(f"trace_version {version!r} no soportada (se leen {READABLE_TRACE_VERSIONS})")
    return trace
