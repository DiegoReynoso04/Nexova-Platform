"""Tickets de RFP desde la terminal (Hito 9): listar, ver el trace y reprocesar los que fallaron.

Se ejecuta en el worker, que ya tiene la base, Redis y el pipeline (PowerShell, desde la raíz):

    docker compose exec worker python /scripts/rfp_tickets.py list
    docker compose exec worker python /scripts/rfp_tickets.py show <ticket_id>
    docker compose exec worker python /scripts/rfp_tickets.py reprocess <ticket_id>
    docker compose exec worker python /scripts/rfp_tickets.py recover

- `list`: los últimos tickets, con su estado de negocio y su estado técnico.
- `show`: sus corridas: nodos en orden, duración, departamentos, llamadas al modelo y errores.
- `reprocess`: vuelve a encolar un ticket en `analizando` que falló o se quedó en la cola. No toca
  uno que se está analizando ni uno ya terminado (`descartado` y `analisis_completo` son finales).
- `recover`: pasa a `failed` los que llevan demasiado tiempo en `running` (el worker también lo hace
  al arrancar y antes de cada análisis).

No imprime el contenido de la RFP ni el análisis: eso se ve en la interfaz. Códigos de salida:
0, hecho; 1, no se puede; 2, falta configuración.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
for path in (ROOT / "services" / "api", ROOT / "services", ROOT / "data" / "pipelines", ROOT / "packages" / "shared"):
    if path.is_dir() and str(path) not in sys.path:  # en la imagen ya están en PYTHONPATH
        sys.path.insert(0, str(path))

from rfp_intake.store import NotReprocessableError, TicketStore  # noqa: E402
from sqlalchemy.exc import SQLAlchemyError  # noqa: E402
from task_queue.client import TaskQueueClient, TaskQueueUnavailableError  # noqa: E402
from task_queue.config import ConfigError as QueueConfigError  # noqa: E402
from task_queue.database import ConfigError, get_engine  # noqa: E402
from task_queue.names import RFP_INTAKE_TASK  # noqa: E402

OWNER = "scripts/rfp_tickets"
DEFAULT_LIMIT = 20


def list_tickets(store: TicketStore, limit: int) -> int:
    for ticket in store.tickets(limit):
        state = ticket.pipeline_state or "-"
        error = f" error={ticket.last_error_cause}/{ticket.last_error_class}" if ticket.last_error_cause else ""
        print(f"{ticket.ticket_id}  {ticket.created_at:%Y-%m-%d %H:%M}  {ticket.status:<17}  {state:<7}  "
              f"intentos={ticket.pipeline_attempts}  {ticket.original_filename}{error}")
    return 0


def show_ticket(store: TicketStore, ticket_id: UUID) -> int:
    runs = store.runs(ticket_id)
    if not runs:
        print("Ese ticket no existe o todavía no tiene ninguna corrida terminada.")
        return 1
    for run in runs:
        trace = run.trace
        print(f"corrida {run.run_id}  intento {run.attempt}  {run.outcome}  {trace['total_ms']} ms  "
              f"llamadas al modelo: {trace['llm_calls']}  departamentos: {', '.join(trace['departments']) or '-'}")
        for node in trace["nodes"]:
            result = "ok" if node["ok"] else f"ERROR {node.get('error_cause')}/{node.get('error_class')}"
            print(f"  +{node['started_ms']:>6} ms  {node['name']:<20} {node['duration_ms']:>6} ms  {result}")
        if trace["errors"]:
            print("  errores: " + ", ".join(f"{name}={count}" for name, count in trace["errors"].items()))
    return 0


def reprocess(store: TicketStore, queue: TaskQueueClient, ticket_id: UUID) -> int:
    try:
        store.requeue(ticket_id)
    except NotReprocessableError as error:
        print(f"No se puede reprocesar: {error}.")
        return 1
    submission = queue.submit(RFP_INTAKE_TASK, {"ticket_id": str(ticket_id)}, owner_id=OWNER)
    print(f"Encolado de nuevo: ticket={ticket_id} tarea={submission.task_id}")
    return 0


def recover(store: TicketStore) -> int:
    recovered = store.recover_stale()
    for ticket_id in recovered:
        print(f"Marcado como failed: {ticket_id}")
    print(f"{len(recovered)} tickets recuperados.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="rfp_tickets.py", description="Tickets de RFP: listar, ver el trace y reprocesar.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list").add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    commands.add_parser("show").add_argument("ticket_id", type=UUID)
    commands.add_parser("reprocess").add_argument("ticket_id", type=UUID)
    commands.add_parser("recover")
    arguments = parser.parse_args(argv)
    try:
        store = TicketStore(get_engine())
        if arguments.command == "list":
            return list_tickets(store, arguments.limit)
        if arguments.command == "show":
            return show_ticket(store, arguments.ticket_id)
        if arguments.command == "reprocess":
            queue = TaskQueueClient.from_redis_url((os.environ.get("REDIS_URL") or "").strip())
            return reprocess(store, queue, arguments.ticket_id)
        return recover(store)
    except (ConfigError, QueueConfigError) as error:
        print(f"Configuración: {error}", file=sys.stderr)
        return 2
    except (SQLAlchemyError, TaskQueueUnavailableError) as error:
        # Solo la clase: el mensaje puede llevar el host de la base o de Redis.
        print(f"La base de datos o la cola no responden ({type(error).__name__}).", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
