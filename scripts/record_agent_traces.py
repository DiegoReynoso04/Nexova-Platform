"""Graba los traces reales del eval del agente (Hito 8, Parte 1) en `data/eval/agent/traces/`.

Ejecuta cada caso de `data/eval/agent/questions.json` con el grafo de producción
(`agent.runner.build_runner`) contra Qdrant y el gateway reales, y guarda su trace como
`traces/<id>.json` (el JSON tal cual lo guarda la API, más `case_id`). El caso con `qdrant_url`
corre con esa URL solo para él: un puerto cerrado simula la caída de Qdrant con el código real.

Antes de escribir, comprueba que ningún trace lleva el valor de `LLM_API_KEY`, `LLM_BASE_URL` ni
`QDRANT_URL`, ni una URL. Los evals (`tests/pipelines/test_agent_evals.py`) leen estos archivos:
no se ejecutan en vivo. El gateway no es determinista: regrabar puede cambiar el texto.

Desde `services/api`, con Qdrant indexado y el venv de `services/api`, en PowerShell:

    $env:QDRANT_URL = "http://127.0.0.1:6333"
    uv run --no-sync --env-file ../../.env python ../../scripts/record_agent_traces.py [id ...]

Con ids, graba solo esos casos.
"""

import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for path in (ROOT / "services", ROOT / "data" / "pipelines"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from agent.runner import build_runner, run_id_of  # noqa: E402

EVAL_DIR = ROOT / "data" / "eval" / "agent"
TRACES_DIR = EVAL_DIR / "traces"
URL = re.compile(r"https?://", re.IGNORECASE)
# Pausa entre casos: el gateway responde 429 tras ~40 llamadas seguidas (docs/rag/analysis.md §7).
PAUSE_SECONDS = 2.0


def secrets_in(text: str) -> list[str]:
    found = [name for name in ("LLM_API_KEY", "LLM_BASE_URL", "QDRANT_URL")
             if os.environ.get(name, "").strip() and os.environ[name].strip() in text]
    return found + (["una URL"] if URL.search(text) else [])


def record(case: dict, directory: Path) -> dict:
    runner = build_runner(directory)
    previous = os.environ.get("QDRANT_URL")
    if "qdrant_url" in case:
        os.environ["QDRANT_URL"] = case["qdrant_url"]
    try:
        run_id = runner.run(case["question"]).run_id
    except Exception as error:  # noqa: BLE001 (el trace del fallo ya está en disco)
        run_id = run_id_of(error)
        print(f"  fallo: {type(error).__name__}", flush=True)
    finally:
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
    with tempfile.TemporaryDirectory() as scratch:
        for case in cases:
            print(f"{case['id']}: {case['question'].strip() or '(vacía)'}", flush=True)
            trace = record(case, Path(scratch))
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
