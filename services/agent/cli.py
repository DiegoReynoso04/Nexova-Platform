"""Consulta de traces y corrida manual del agente.

Con Docker (la carpeta de traces de la API, `/app/api/data/agent_traces`, montada desde
`services/api/data/agent_traces`):

    docker compose exec api python -m agent.cli show <run_id>
    docker compose exec api python -m agent.cli list --limit 10
    docker compose exec api python -m agent.cli run "¿Cuánto cuesta un programa de formación de 8 semanas?"

La carpeta es `--traces-dir`, o `AGENT_TRACES_DIR`, o `data/agent_traces` relativa al directorio actual
(en la imagen, `/app/api`). `show` imprime el JSON tal cual; `list`, una línea por trace con las
fuentes usadas en orden (sin la pregunta ni la respuesta); `run` ejecuta el grafo real (enrutador,
Qdrant y gateway), guarda el trace e imprime `run_id` y respuesta. `run` no tiene los lectores de la
API: una pregunta que el enrutador mande a una tool responde con el fallback `unavailable` (las tools,
por `POST /agent/query`). Salida: 0 bien, 1 trace inexistente o corrida fallida, 2 uso incorrecto.
"""

import argparse
import json
import os
import sys
from pathlib import Path

DEFAULT_TRACES_DIR = Path("data") / "agent_traces"


def traces_dir(value: str | None) -> Path:
    return Path(value or os.environ.get("AGENT_TRACES_DIR", "").strip() or DEFAULT_TRACES_DIR)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m agent.cli", description="Traces del agente LangGraph de Nexova.")
    parser.add_argument("--traces-dir", help="carpeta de traces (por defecto AGENT_TRACES_DIR o data/agent_traces)")
    commands = parser.add_subparsers(dest="command", required=True)
    show = commands.add_parser("show", help="imprime el trace de una corrida")
    show.add_argument("run_id")
    listing = commands.add_parser("list", help="los traces más recientes, uno por línea")
    listing.add_argument("--limit", type=int, default=20)
    run = commands.add_parser("run", help="ejecuta el grafo real con una pregunta y guarda su trace")
    run.add_argument("question")
    args = parser.parse_args(argv)

    from agent.tracing import TraceStore, TraceVersionError, sources_of  # noqa: PLC0415 (la ayuda de la CLI no carga langgraph)

    store = TraceStore(traces_dir(args.traces_dir))
    if args.command == "show":
        try:
            trace = store.load(args.run_id)
        except TraceVersionError as error:
            print(str(error), file=sys.stderr)
            return 1
        except ValueError:
            print(f"run_id no válido: {args.run_id!r} (debe ser un UUID)", file=sys.stderr)
            return 2
        except FileNotFoundError:
            print(f"no hay trace para {args.run_id} en {store.directory}", file=sys.stderr)
            return 1
        print(json.dumps(trace, ensure_ascii=False, indent=2))
        return 0
    if args.command == "list":
        for trace in store.latest(args.limit):
            sources = ",".join(sources_of(trace)) or "-"
            print(f"{trace['run_id']}  {trace['created_at']}  {trace['outcome']:<16} {trace['duration_ms']:>9} ms  "
                  f"{sources:<20} {' → '.join(trace['path'])}")
        return 0

    from agent.runner import build_runner, run_id_of  # noqa: PLC0415

    runner = build_runner(store.directory)
    try:
        result = runner.run(args.question)
    except Exception as error:  # noqa: BLE001 (el trace del fallo ya está guardado; nunca el mensaje)
        print(f"la corrida falló: {type(error).__name__}; run_id: {run_id_of(error)}", file=sys.stderr)
        return 1
    print(f"run_id: {result.run_id}\noutcome: {result.outcome}\n\n{result.answer or result.error}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
