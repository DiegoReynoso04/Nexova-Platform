"""Graba los traces reales del eval del agente (Hito 8, Partes 1 y 2) en `data/eval/agent/traces/`.

Ejecuta cada caso de `data/eval/agent/questions.json` con el grafo de producción
(`agent.runner.build_runner`: el enrutador, Qdrant y el gateway reales) y guarda su trace como
`traces/<id>.json` (el JSON tal cual lo guarda la API, más `case_id`). El caso con `qdrant_url`
corre con esa URL solo para él: un puerto cerrado simula la caída de Qdrant con el código real.

Parte 2: las tools leen los servicios reales con los lectores de la API
(`app/modules/agent/readers.py`), solo con lecturas: el gestor de incidencias de
`services/api/data/incidents.json` (o `INCIDENTS_DB_PATH`) y el inventario de `DATABASE_URL`, en una
sesión `READ ONLY` que siempre se deshace. El script comprueba que `incidents.json` acaba con el
mismo SHA-256. El caso con `"incidents_reader": "slow"` envuelve el lector real en uno que no
responde: simula un gestor colgado sin parar ni romper el real (el timeout de 3 s es el de producción).

Antes de escribir, comprueba que ningún trace lleva el valor de `LLM_API_KEY`, `LLM_BASE_URL`,
`QDRANT_URL` ni `DATABASE_URL`, ni una URL, ni una clave `description`. Los evals (`tests/pipelines/test_agent_evals.py`) leen estos archivos:
no se ejecutan en vivo. El gateway no es determinista: regrabar puede cambiar el texto.

Desde `services/api`, con Qdrant indexado y el venv de `services/api`, en PowerShell:

    $env:QDRANT_URL = "http://127.0.0.1:6333"
    uv run --no-sync --env-file ../../.env python ../../scripts/record_agent_traces.py [id ...]

Con ids, graba solo esos casos.
"""

import hashlib
import json
import os
import re
import sys
import tempfile
import threading
import time
from pathlib import Path
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
for path in (ROOT / "services", ROOT / "data" / "pipelines", ROOT / "services" / "api"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from agent.runner import build_runner, run_id_of  # noqa: E402
from agent.tools import IncidentReader, InventoryReader  # noqa: E402
from app.modules.agent.readers import IncidentRepositoryReader, InventoryServiceReader  # noqa: E402
from app.modules.incident_manager.repository import IncidentRepository  # noqa: E402
from app.modules.inventory.database import build_engine  # noqa: E402

EVAL_DIR = ROOT / "data" / "eval" / "agent"
TRACES_DIR = EVAL_DIR / "traces"
URL = re.compile(r"https?://", re.IGNORECASE)
# Pausa entre casos: el gateway responde 429 tras ~40 llamadas seguidas (docs/rag/analysis.md §7).
PAUSE_SECONDS = 2.0


def secrets_in(text: str) -> list[str]:
    found = [name for name in ("LLM_API_KEY", "LLM_BASE_URL", "QDRANT_URL", "DATABASE_URL")
             if os.environ.get(name, "").strip() and os.environ[name].strip() in text]
    return found + (["una URL"] if URL.search(text) else []) + (["una description"] if '"description"' in text else [])


INCIDENTS_DB = Path(os.environ.get("INCIDENTS_DB_PATH", "").strip() or ROOT / "services" / "api" / "data" / "incidents.json")
# Lo que tarda el lector colgado antes de rendirse: muy por encima del timeout de 3 s de la tool.
HANG_SECONDS = 30


class HangingIncidentReader:
    """Un gestor de incidencias que no responde: delega en el real cuando ya es tarde (nunca, en la
    práctica: la tool se rinde a los 3 s y el hilo daemon se suelta al terminar el caso)."""

    def __init__(self, reader: IncidentReader, release: threading.Event) -> None:
        self._reader, self._release = reader, release

    def get(self, incident_id: UUID) -> object:
        self._release.wait(HANG_SECONDS)
        return self._reader.get(incident_id)

    def find(self, **filters: object) -> object:
        self._release.wait(HANG_SECONDS)
        return self._reader.find(**filters)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def record(case: dict, directory: Path, incidents: IncidentReader, inventory: InventoryReader) -> dict:
    release = threading.Event()
    if case.get("incidents_reader") == "slow":
        incidents = HangingIncidentReader(incidents, release)
    runner = build_runner(directory, incidents=incidents, inventory=inventory)
    previous = os.environ.get("QDRANT_URL")
    if "qdrant_url" in case:
        os.environ["QDRANT_URL"] = case["qdrant_url"]
    try:
        run_id = runner.run(case["question"]).run_id
    except Exception as error:  # noqa: BLE001 (el trace del fallo ya está en disco)
        run_id = run_id_of(error)
        print(f"  fallo: {type(error).__name__}", flush=True)
    finally:
        release.set()
        if previous is None:
            os.environ.pop("QDRANT_URL", None)
        else:
            os.environ["QDRANT_URL"] = previous
    trace = json.loads((directory / f"{run_id}.json").read_text(encoding="utf-8"))
    return {"case_id": case["id"], **trace}


def main(argv: list[str] | None = None) -> int:
    """Sin argumentos, graba todos los casos; con ids, solo esos (los demás traces no se tocan)."""
    only = set(sys.argv[1:] if argv is None else argv)
    cases = json.loads((EVAL_DIR / "questions.json").read_text(encoding="utf-8"))["cases"]
    unknown = only - {case["id"] for case in cases}
    if unknown:
        print(f"casos desconocidos: {', '.join(sorted(unknown))}", file=sys.stderr)
        return 2
    cases = [case for case in cases if not only or case["id"] in only]
    TRACES_DIR.mkdir(parents=True, exist_ok=True)
    before = digest(INCIDENTS_DB)
    incidents = IncidentRepositoryReader(IncidentRepository(INCIDENTS_DB))
    engine = build_engine(os.environ.get("DATABASE_URL", "").strip())
    inventory = InventoryServiceReader(engine)
    try:
        with tempfile.TemporaryDirectory() as scratch:
            status = record_all(cases, Path(scratch), incidents, inventory)
    finally:
        engine.dispose()
    if digest(INCIDENTS_DB) != before:
        print("incidents.json ha cambiado durante la grabación", file=sys.stderr)
        return 1
    return status


def record_all(cases: list[dict], scratch: Path, incidents: IncidentReader, inventory: InventoryReader) -> int:
    for case in cases:
        print(f"{case['id']}: {case['question'].strip() or '(vacía)'}", flush=True)
        trace = record(case, scratch, incidents, inventory)
        text = json.dumps(trace, ensure_ascii=False, indent=2) + "\n"
        leaks = secrets_in(text)
        if leaks:
            print(f"  NO se guarda: el trace contiene {', '.join(leaks)}", file=sys.stderr)
            return 1
        (TRACES_DIR / f"{case['id']}.json").write_text(text, encoding="utf-8", newline="\n")
        print(f"  {trace['outcome']} · {' → '.join(trace['path'])} · {trace['duration_ms']} ms", flush=True)
        time.sleep(PAUSE_SECONDS)
    return 0


if __name__ == "__main__":
    sys.exit(main())
