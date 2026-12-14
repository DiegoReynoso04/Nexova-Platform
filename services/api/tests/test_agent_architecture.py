"""Agente LangGraph (Hito 8, Parte 1): comprobaciones estáticas de imagen, Compose, dependencias e importaciones.

- La imagen copia `services/agent` junto a `app/` (`COPY agent ./agent`) y Compose lo monta en
  `api` (y solo en `api`): la lista exacta de librerías de `services/` que entran en cada sitio.
- `langgraph` es la única dependencia nueva: rango acotado, en la imagen, y ni `langsmith` ni
  `langchain-openai` ni un checkpointer persistente como dependencias directas.
- `services/agent` no importa FastAPI ni `app`, no habla con `openai`/`qdrant_client` por su
  cuenta, importa `knowledge_rag` solo dentro de funciones y nunca llama a `query()`.
- Parte 2: `knowledge_index` (el cliente LLM del RAG) solo lo importa el enrutador, dentro de una
  función (`agent/router.py`), y las tools son de solo lectura (`ReadOnlyToolsTests`).
- En `app/`, solo `app/modules/agent/` importa `agent`, y nadie importa `langgraph` ni `langchain*`.
- Ni Compose ni `.env.example` activan LangSmith.

Ver `docs/agent/analysis.md` §4 (A, E y la nota sobre LangSmith de §3).
"""

import ast
import re
import tomllib
import unittest

from .support import APP_DIR, REPO_ROOT, SERVICE_ROOT

AGENT_DIR = REPO_ROOT / "services" / "agent"
DOCKERFILE = (REPO_ROOT / "services" / "Dockerfile").read_text(encoding="utf-8")
COMPOSE = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
ENV_EXAMPLE = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
# Lo que nunca importa el agente: el servidor web, la app, y los SDK que ya envuelve knowledge_rag.
FORBIDDEN_IN_AGENT = {"fastapi", "starlette", "uvicorn", "app", "openai", "qdrant_client", "knowledge_index"}
# La única excepción (Parte 2, decisión G): el enrutador usa el cliente LLM de `knowledge_index`,
# importado dentro de una función de este archivo.
ROUTER = AGENT_DIR / "router.py"
# Dependencias que no están autorizadas como directas (la primera llega como transitiva).
UNAUTHORISED_DIRECT = ("langsmith", "langchain", "langchain-openai", "langchain-community", "langgraph-checkpoint-sqlite",
                       "langgraph-checkpoint-postgres")
LANGSMITH_SWITCHES = re.compile(r"\b(LANGSMITH_\w+|LANGCHAIN_\w+)\s*[:=]")


def parse(path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"))


def imported_modules(tree: ast.AST) -> list[str]:
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.append(node.module)
    return names


def top_level_imports(tree: ast.Module) -> list[str]:
    """Las importaciones del cuerpo del módulo (no las de dentro de funciones)."""
    return imported_modules(ast.Module(body=[node for node in tree.body if isinstance(node, (ast.Import, ast.ImportFrom))],
                                       type_ignores=[]))


def service_block(name: str) -> str:
    match = re.search(rf"^  {re.escape(name)}:\n(?P<body>(?:(?:    .*|\s*)\n)+)", COMPOSE, re.MULTILINE)
    if match is None:
        raise AssertionError(f"no service {name!r} in docker-compose.yml")
    return match.group("body")


def locked_version(name: str) -> str:
    lock = tomllib.loads((SERVICE_ROOT / "uv.lock").read_text(encoding="utf-8"))
    return next(package["version"] for package in lock["package"] if package["name"] == name)


def agent_sources() -> list:
    return sorted(AGENT_DIR.glob("*.py"))


class ImageAndComposeTests(unittest.TestCase):
    def test_the_image_copies_exactly_these_services_libraries_next_to_app(self) -> None:
        copies = re.findall(r"(?m)^COPY (\w+) \./(\w+)$", DOCKERFILE)
        self.assertEqual(copies, [("telemetry", "telemetry"), ("reporting", "reporting"), ("task_queue", "task_queue"),
                                  ("job_runner", "job_runner"), ("agent", "agent")])

    def test_compose_mounts_the_agent_only_in_the_api(self) -> None:
        api_mounts = {line.strip() for line in service_block("api").splitlines() if line.strip().startswith("- ./services/")}
        self.assertEqual(api_mounts, {
            "- ./services/api/app:/app/api/app",
            "- ./services/telemetry:/app/api/telemetry",
            "- ./services/reporting:/app/api/reporting",
            "- ./services/task_queue:/app/api/task_queue",
            "- ./services/job_runner:/app/api/job_runner",
            "- ./services/agent:/app/api/agent",
            "- ./services/api/data:/app/api/data",
        })
        for service in ("worker", "flower", "ui"):
            with self.subTest(service=service):
                self.assertNotIn("services/agent", service_block(service))

    def test_the_agent_package_exists(self) -> None:
        self.assertTrue((AGENT_DIR / "__init__.py").is_file())


class DependencyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.pyproject = tomllib.loads((SERVICE_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        self.dependencies = self.pyproject["project"]["dependencies"]

    def test_langgraph_is_a_bounded_api_dependency(self) -> None:
        major, minor, _ = locked_version("langgraph").split(".")
        self.assertIn(f"langgraph>={major}.{minor},<{major}.{int(minor) + 1}", self.dependencies)

    def test_langgraph_is_in_the_api_image(self) -> None:
        requirements = (SERVICE_ROOT / "requirements.txt").read_text(encoding="utf-8")
        self.assertRegex(requirements, rf"(?m)^langgraph=={re.escape(locked_version('langgraph'))} \\$")

    def test_no_unauthorised_direct_dependency(self) -> None:
        declared = {re.match(r"[A-Za-z0-9._-]+", spec).group(0).lower() for spec in self.dependencies}  # type: ignore[union-attr]
        for group in self.pyproject.get("dependency-groups", {}).values():
            declared |= {re.match(r"[A-Za-z0-9._-]+", spec).group(0).lower() for spec in group}  # type: ignore[union-attr]
        for name in UNAUTHORISED_DIRECT:
            with self.subTest(name=name):
                self.assertNotIn(name, declared)

    def test_no_persistent_checkpointer_or_openai_integration_in_the_lock(self) -> None:
        lock = tomllib.loads((SERVICE_ROOT / "uv.lock").read_text(encoding="utf-8"))
        names = {package["name"] for package in lock["package"]}
        for name in ("langchain-openai", "langgraph-checkpoint-sqlite", "langgraph-checkpoint-postgres", "langchain"):
            with self.subTest(name=name):
                self.assertNotIn(name, names)


class AgentImportTests(unittest.TestCase):
    def test_no_forbidden_import(self) -> None:
        for path in agent_sources():
            for module in imported_modules(parse(path)):
                if path == ROUTER and module == "knowledge_index":
                    continue
                with self.subTest(file=path.name, module=module):
                    self.assertNotIn(module.split(".")[0], FORBIDDEN_IN_AGENT)

    def test_only_the_router_imports_knowledge_index_and_only_inside_a_function(self) -> None:
        importers = [path.name for path in agent_sources() if "knowledge_index" in imported_modules(parse(path))]
        self.assertEqual(importers, ["router.py"])
        self.assertNotIn("knowledge_index", top_level_imports(parse(ROUTER)))

    def test_knowledge_rag_is_only_imported_inside_functions(self) -> None:
        """Compilar el grafo no debe leer la configuración del RAG (decisión E)."""
        for path in agent_sources():
            with self.subTest(file=path.name):
                self.assertNotIn("knowledge_rag", {name.split(".")[0] for name in top_level_imports(parse(path))})

    def test_no_module_calls_query(self) -> None:
        """Los nodos llaman a `retrieve()` y a `generate_answer()`, nunca a `query()` (regla dura)."""
        for path in agent_sources():
            calls = [node for node in ast.walk(parse(path)) if isinstance(node, ast.Call)
                     and isinstance(node.func, ast.Attribute) and node.func.attr == "query"]
            with self.subTest(file=path.name):
                self.assertEqual(calls, [])


class ApiImportTests(unittest.TestCase):
    def test_only_the_agent_module_imports_agent_and_nobody_imports_langgraph(self) -> None:
        for path in APP_DIR.rglob("*.py"):
            relative = path.relative_to(APP_DIR).as_posix()
            for module in imported_modules(parse(path)):
                root = module.split(".")[0]
                with self.subTest(file=relative, module=module):
                    self.assertNotIn(root, {"langgraph", "langchain", "langchain_core", "langsmith"})
                    if root == "agent":
                        self.assertTrue(relative.startswith("modules/agent/"), relative)


READERS = APP_DIR / "modules" / "agent" / "readers.py"
# El código de las tools (Parte 2): las tools, sus nodos, sus respuestas y los adaptadores de la API.
TOOL_CODE = (AGENT_DIR / "tools.py", AGENT_DIR / "nodes.py", AGENT_DIR / "answers.py", READERS)
# Las escrituras del repositorio de incidencias, del servicio de inventario, de TinyDB y de una sesión
# SQLAlchemy. Cualquier `add_*` también (`add_inbound_order`, `add_outbound_order`, `add_all`).
WRITE_METHODS = {
    "create", "change_status", "seed",
    "create_asset", "create_inbound_order", "create_outbound_order",
    "insert", "insert_multiple", "update", "upsert", "remove", "truncate", "drop_table", "drop_tables",
    "add", "commit", "flush", "merge", "delete", "bulk_save_objects", "write",
}
# Lo único que los adaptadores llaman de cada servicio.
REPOSITORY_READS = {"get", "find"}
SERVICE_READS = {"get_asset", "list_assets"}
READ_ONLY_SQL = re.compile(r"^(SET TRANSACTION READ ONLY|SET LOCAL statement_timeout = \{STATEMENT_TIMEOUT_MS\}|PRAGMA query_only = (ON|OFF))$")


def called_attributes(tree: ast.AST) -> list[tuple[str, str]]:
    """(objeto, método) de cada llamada `objeto.método(...)`; el objeto, como texto."""
    return [(ast.unparse(node.func.value), node.func.attr) for node in ast.walk(tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)]


class ReadOnlyToolsTests(unittest.TestCase):
    """Las tools son de solo lectura: ningún método de escritura en su código ni en sus adaptadores."""

    def test_the_tools_and_their_readers_never_call_a_write_method(self) -> None:
        for path in TOOL_CODE:
            for owner, method in called_attributes(parse(path)):
                with self.subTest(file=path.name, call=f"{owner}.{method}"):
                    self.assertNotIn(method, WRITE_METHODS)
                    self.assertFalse(method.startswith("add_"), method)

    def test_the_readers_only_call_the_read_methods_of_the_repository_and_the_service(self) -> None:
        calls = called_attributes(parse(READERS))
        self.assertEqual({method for owner, method in calls if owner == "self._repository"}, REPOSITORY_READS)
        self.assertEqual({method for owner, method in calls if owner == "inventory_service"}, SERVICE_READS)

    def test_the_readers_only_run_read_only_sql_and_always_roll_back(self) -> None:
        tree = parse(READERS)
        statements = [ast.unparse(node.args[0]).strip("'\"f") for node in ast.walk(tree)
                      if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "text"]
        self.assertTrue(statements)
        for statement in statements:
            with self.subTest(sql=statement):
                self.assertRegex(statement, READ_ONLY_SQL)
        self.assertIn("rollback", {method for _, method in called_attributes(tree)})

    def test_the_readers_keep_their_service_private(self) -> None:
        slots = [name for node in ast.walk(parse(READERS))
                 if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and node.targets[0].id == "__slots__"
                 for name in ast.literal_eval(node.value)]
        self.assertEqual(sorted(slots), ["_engine", "_repository"])


class LangSmithIsNeverSwitchedOnTests(unittest.TestCase):
    def test_compose_and_env_example_do_not_set_langsmith_variables(self) -> None:
        for name, text in (("docker-compose.yml", COMPOSE), (".env.example", ENV_EXAMPLE)):
            settings = [line for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]
            with self.subTest(file=name):
                self.assertEqual([line for line in settings if LANGSMITH_SWITCHES.search(line)], [])


if __name__ == "__main__":
    unittest.main()
