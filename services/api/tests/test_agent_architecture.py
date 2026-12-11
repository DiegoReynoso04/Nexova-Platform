"""Agente LangGraph (Hito 8, Parte 1): comprobaciones estáticas de imagen, Compose, dependencias e importaciones.

- La imagen copia `services/agent` junto a `app/` (`COPY agent ./agent`) y Compose lo monta en
  `api` (y solo en `api`): la lista exacta de librerías de `services/` que entran en cada sitio.
- `langgraph` es la única dependencia nueva: rango acotado, en la imagen, y ni `langsmith` ni
  `langchain-openai` ni un checkpointer persistente como dependencias directas.
- `services/agent` no importa FastAPI ni `app`, no habla con `openai`/`qdrant_client` por su
  cuenta, importa `knowledge_rag` solo dentro de funciones y nunca llama a `query()`.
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
                with self.subTest(file=path.name, module=module):
                    self.assertNotIn(module.split(".")[0], FORBIDDEN_IN_AGENT)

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


class LangSmithIsNeverSwitchedOnTests(unittest.TestCase):
    def test_compose_and_env_example_do_not_set_langsmith_variables(self) -> None:
        for name, text in (("docker-compose.yml", COMPOSE), (".env.example", ENV_EXAMPLE)):
            settings = [line for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]
            with self.subTest(file=name):
                self.assertEqual([line for line in settings if LANGSMITH_SWITCHES.search(line)], [])


if __name__ == "__main__":
    unittest.main()
