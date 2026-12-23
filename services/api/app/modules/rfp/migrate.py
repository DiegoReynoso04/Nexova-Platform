"""Crea las tablas `rfp_*` y lo que les falte (Hito 9, Partes 1 y 2). Solo añade, con una excepción: `rfp_tickets.status`.

Ejecución (desde `services/api`, con el venv del servicio, o en el contenedor `api`):

    python -m app.modules.rfp.migrate --dry-run   # imprime la SQL pendiente, no escribe
    python -m app.modules.rfp.migrate             # la aplica, en una transacción

**Nunca la ejecuta la API sola.** Con un host que no es local (Supabase, la base de la
demo) se niega salvo con `--allow-demo`, que solo se usa con la autorización del usuario.

- El DDL se compila de los modelos (`models.py`), para que no diverjan.
- Una columna nueva lleva dentro su `CHECK`: así no hace falta tocar una restricción que ya existe.
- **La excepción, autorizada por el usuario:** `status` es la única fuente del estado de negocio. Si su
  `CHECK` no admite los estados de la Parte 2, se sustituye; si queda la columna `response_status` de
  una versión anterior de esa parte, su valor se copia a `status` y la columna se borra.
- RLS sin políticas en todas las tablas y `REVOKE ALL` a `PUBLIC` y a los roles de la Data
  API de Supabase que existan: solo entra la API, que conecta como dueña. Antes de confirmar
  se comprueba que ninguno de esos roles conserva privilegios; si no, se deshace todo.
- Idempotente: solo emite lo que falta. Una segunda ejecución dice «Nada que migrar».
- Solo PostgreSQL. Códigos de salida: 0 bien; 1 configuración o rechazo; 2 base no
  disponible. Los mensajes nunca llevan la URL, el usuario ni la contraseña.
"""

import argparse
import sys
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import CheckConstraint, Column, Connection, Engine, Table, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.schema import CreateColumn, CreateIndex, CreateTable
from sqlalchemy.sql import visitors

from app.core.config import ConfigError, Settings
from app.modules.inventory.database import build_engine

from nexova_shared.rfp import TicketStatus

from .models import RFP_TABLES, RfpTicket

POSTGRESQL_BACKEND = "postgresql"
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
SUPABASE_ROLES = ("anon", "authenticated", "service_role")
TABLE_PRIVILEGES = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")

TICKETS = RfpTicket.__tablename__
STATUS_CHECK = "ck_rfp_tickets_status"
# Donde una versión anterior de la Parte 2 guardaba su estado, con su propio `CHECK`.
OLD_STATUS_COLUMN = "response_status"

CONFIG_ERROR_EXIT = 1
DATABASE_UNAVAILABLE_EXIT = 2


class StillGrantedError(Exception):
    """Tras el `REVOKE`, un rol de la Data API conserva privilegios. Se deshace todo."""


@dataclass(frozen=True, slots=True)
class TableState:
    """Lo que ya existe de una tabla. `granted`: `PUBLIC` o un rol de Supabase tiene privilegios."""

    exists: bool = False
    columns: frozenset[str] = frozenset()
    indexes: frozenset[str] = frozenset()
    row_level_security: bool = False
    granted: bool = False
    # Solo de `rfp_tickets`: los estados que admite su `CHECK` (vacío si no lo tiene).
    statuses: frozenset[str] = frozenset()


def _compiled(element: CreateTable | CreateIndex | CreateColumn | CheckConstraint) -> str:
    return " ".join(str(element.compile(dialect=postgresql.dialect())).split())


def _columns_of(constraint: CheckConstraint) -> set[str]:
    return {str(element.name) for element in visitors.iterate(constraint.sqltext) if element.__visit_name__ == "column"}


def _check(constraint: CheckConstraint) -> str:
    condition = constraint.sqltext.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})
    return f"CONSTRAINT {constraint.name} CHECK ({condition})"


def add_column_statement(table: Table, column: Column) -> str:
    """La columna, con las restricciones `CHECK` que solo hablan de ella."""
    checks = sorted((item for item in table.constraints if isinstance(item, CheckConstraint) and _columns_of(item) == {column.name}),
                    key=lambda item: str(item.name))
    return " ".join([f"ALTER TABLE {table.name} ADD COLUMN IF NOT EXISTS {_compiled(CreateColumn(column))}", *map(_check, checks)])


def status_statements(state: TableState) -> list[str]:
    """Lo que falta para que `status` guarde todos los estados. El `CHECK`, primero: la copia ya usa los nuevos."""
    statements = []
    if not state.statuses.issuperset(TicketStatus):
        check = next(item for item in RfpTicket.__table__.constraints if item.name == STATUS_CHECK)  # type: ignore[attr-defined]
        statements.append(f"ALTER TABLE {TICKETS} DROP CONSTRAINT IF EXISTS {STATUS_CHECK}, ADD {_check(check)}")
    if OLD_STATUS_COLUMN in state.columns:  # su CHECK se borra con ella
        statements += [f"UPDATE {TICKETS} SET status = {OLD_STATUS_COLUMN} WHERE {OLD_STATUS_COLUMN} IS NOT NULL",
                       f"ALTER TABLE {TICKETS} DROP COLUMN {OLD_STATUS_COLUMN}"]
    return statements


def revoke_statement(table: str, supabase_roles: Sequence[str]) -> str:
    return f"REVOKE ALL ON {table} FROM {', '.join(('PUBLIC', *supabase_roles))}"


def pending_statements(states: dict[str, TableState], supabase_roles: Sequence[str] = ()) -> list[str]:
    """La SQL que falta, en orden: por cada tabla, la tabla o sus columnas nuevas, sus índices, RLS y permisos."""
    statements: list[str] = []
    for table in RFP_TABLES:
        state = states.get(table.name, TableState())
        if not state.exists:
            statements.append(_compiled(CreateTable(table, if_not_exists=True)))
        else:
            statements += [add_column_statement(table, column) for column in table.columns if column.name not in state.columns]
            if table.name == TICKETS:
                statements += status_statements(state)
        for index in sorted(table.indexes, key=lambda item: str(item.name)):
            if index.name not in state.indexes:
                statements.append(_compiled(CreateIndex(index, if_not_exists=True)))
        if not state.row_level_security:
            statements.append(f"ALTER TABLE {table.name} ENABLE ROW LEVEL SECURITY")
        if not state.exists or state.granted:
            statements.append(revoke_statement(table.name, supabase_roles))
    return statements


def _supabase_roles(connection: Connection) -> tuple[str, ...]:
    return tuple(connection.execute(
        text("SELECT rolname FROM pg_roles WHERE rolname = ANY(CAST(:roles AS text[])) ORDER BY rolname"),
        {"roles": list(SUPABASE_ROLES)},
    ).scalars())


def _granted(connection: Connection, table: str, roles: Sequence[str]) -> bool:
    public = connection.execute(
        text("SELECT EXISTS (SELECT 1 FROM pg_class c, aclexplode(c.relacl) a WHERE c.oid = to_regclass(:table) AND a.grantee = 0)"),
        {"table": f"public.{table}"},
    ).scalar_one()
    if public or not roles:
        return bool(public)
    return bool(connection.execute(
        text(
            "SELECT EXISTS (SELECT 1 FROM unnest(CAST(:roles AS text[])) AS role, unnest(CAST(:privileges AS text[])) AS privilege "
            "WHERE has_table_privilege(role, :table, privilege))"
        ),
        {"roles": list(roles), "privileges": list(TABLE_PRIVILEGES), "table": f"public.{table}"},
    ).scalar_one())


def _state_of(connection: Connection, table: Table, roles: Sequence[str]) -> TableState:
    qualified = {"table": f"public.{table.name}"}
    if not connection.execute(text("SELECT to_regclass(:table) IS NOT NULL"), qualified).scalar_one():
        return TableState()
    columns = connection.execute(
        text("SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' AND table_name = :table"), {"table": table.name}
    ).scalars().all()
    indexes = connection.execute(
        text("SELECT indexname FROM pg_indexes WHERE schemaname = 'public' AND tablename = :table"), {"table": table.name}
    ).scalars()
    security = connection.execute(text("SELECT relrowsecurity FROM pg_class WHERE oid = to_regclass(:table)"), qualified).scalar_one()
    check = connection.execute(
        text("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid = to_regclass(:table) AND conname = :name"),
        qualified | {"name": STATUS_CHECK},
    ).scalar_one_or_none()
    return TableState(True, frozenset(columns), frozenset(indexes), bool(security), _granted(connection, table.name, roles),
                      frozenset((check or "").split("'")[1::2]))  # los literales van entre comillas


def migrate(engine: Engine, *, dry_run: bool) -> list[str]:
    """Aplica (o, con `dry_run`, solo devuelve) la SQL pendiente, en una sola transacción."""
    with engine.connect() as connection:
        roles = _supabase_roles(connection)
        states = {table.name: _state_of(connection, table, roles) for table in RFP_TABLES}
    statements = pending_statements(states, roles)
    if statements and not dry_run:
        with engine.begin() as connection:
            for statement in statements:
                connection.execute(text(statement))
            if any(_granted(connection, table.name, roles) for table in RFP_TABLES):
                raise StillGrantedError()
    return statements


def run(argv: Sequence[str] | None = None, settings: Settings | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.modules.rfp.migrate", description="Crea las tablas rfp_* y sus columnas nuevas en la base de DATABASE_URL."
    )
    parser.add_argument("--dry-run", action="store_true", help="Solo imprime la SQL pendiente; no escribe nada")
    parser.add_argument("--allow-demo", action="store_true",
                        help="Permite una base que no es local (la demo). Solo con la autorización del usuario")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exit_request:
        return CONFIG_ERROR_EXIT if exit_request.code else 0

    try:
        settings = settings if settings is not None else Settings.from_env()
        settings.require_database()
        engine = build_engine(settings.database_url)
    except ConfigError as error:
        # Los mensajes de ConfigError nombran la variable, nunca su valor.
        print(f"Error de configuración: {error}", file=sys.stderr)
        return CONFIG_ERROR_EXIT
    refusal: str | None = None
    if engine.dialect.name != POSTGRESQL_BACKEND:
        refusal = "la migración solo se aplica a PostgreSQL."
    elif engine.url.host not in LOCAL_HOSTS and not args.allow_demo:
        refusal = "la base no es local. En la demo hace falta --allow-demo (y la autorización del usuario)."
    if refusal is not None:
        engine.dispose()
        print(f"Error de configuración: {refusal}", file=sys.stderr)
        return CONFIG_ERROR_EXIT

    failure: str | None = None
    statements: list[str] = []
    try:
        statements = migrate(engine, dry_run=args.dry_run)
    except StillGrantedError:
        refusal = "tras el REVOKE, un rol conserva privilegios. Se ha deshecho todo."
    except SQLAlchemyError as error:
        failure = type(error).__name__
    finally:
        engine.dispose()
    if refusal is not None:
        print(f"Error: {refusal}", file=sys.stderr)
        return CONFIG_ERROR_EXIT
    if failure is not None:
        print(f"Error: la base de datos no está disponible o rechazó la operación ({failure}). No se ha cambiado nada.",
              file=sys.stderr)
        return DATABASE_UNAVAILABLE_EXIT

    if not statements:
        print("Nada que migrar: las tablas rfp_*, sus columnas, sus estados, sus índices, RLS y los permisos ya están.")
        return 0
    print("SQL pendiente (no se ha aplicado):" if args.dry_run else "Aplicado en una transacción:")
    for statement in statements:
        print(f"  {statement};")
    return 0


def main() -> None:
    sys.exit(run())


if __name__ == "__main__":
    main()
