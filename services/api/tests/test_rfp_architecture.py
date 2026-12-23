"""Recepción de RFPs (Hito 9): comprobaciones estáticas de dónde vive cada pieza y qué recibe cada contenedor.

- Los grafos están en `data/pipelines/rfp_intake` y `rfp_response`; en la API nadie importa `langgraph`,
  esos paquetes ni el conversor, y el módulo no ejecuta nada en segundo plano dentro del proceso HTTP.
- Los dos entran en la imagen (que comparten API y worker) y Compose los monta solo en el worker.
- El worker recibe, además de su lista blanca, las cuatro variables del modelo y `QDRANT_URL`, y nada más.
- Los datos de NLTK van en la imagen, fijados por commit y SHA-256. Los PDF nunca van a git.
"""

import ast
import os
import re
import subprocess
import sys
import unittest

from .support import APP_DIR, REPO_ROOT, SERVICE_ROOT

GRAPH_DIRS = [REPO_ROOT / "data" / "pipelines" / name for name in ("rfp_intake", "rfp_response")]
RFP_MODULE = APP_DIR / "modules" / "rfp"
DOCKERFILE = (REPO_ROOT / "services" / "Dockerfile").read_text(encoding="utf-8")
COMPOSE = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
LLM_VARIABLES = {"LLM_BASE_URL", "LLM_API_KEY", "EMBEDDING_MODEL", "GENERATION_MODEL"}
ONLY_IN_THE_WORKER = {"langgraph", "langchain_core", "rfp_intake", "rfp_response", "markitdown", "readability", "nltk", "openai"}


def service_block(name: str) -> list[str]:
    match = re.search(rf"^  {re.escape(name)}:\n(?P<body>(?:(?:    .*|\s*)\n)+)", COMPOSE, re.MULTILINE)
    assert match is not None
    return [line.strip() for line in match.group("body").splitlines() if line.strip() and not line.lstrip().startswith("#")]


def imported_roots(path) -> set[str]:  # noqa: ANN001
    roots: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            roots |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            roots.add(node.module.split(".")[0])
    return roots


class WhereTheGraphLivesTests(unittest.TestCase):
    def test_the_graph_is_in_data_pipelines(self) -> None:
        for directory in GRAPH_DIRS:
            self.assertTrue((directory / "__init__.py").is_file())
            self.assertTrue((directory / "graph.py").is_file())
        self.assertEqual([path.name for path in RFP_MODULE.glob("*graph*")], [])

    def test_the_api_never_imports_what_runs_in_the_worker(self) -> None:
        for path in RFP_MODULE.glob("*.py"):
            with self.subTest(file=path.name):
                self.assertEqual(imported_roots(path) & ONLY_IN_THE_WORKER, set())

    def test_nothing_runs_in_the_http_process(self) -> None:
        """Ni `BackgroundTasks` ni hilos: el trabajo va a la cola."""
        for path in RFP_MODULE.glob("*.py"):
            with self.subTest(file=path.name):
                self.assertNotIn("BackgroundTasks", path.read_text(encoding="utf-8"))
                self.assertEqual(imported_roots(path) & {"threading", "asyncio", "concurrent", "subprocess"}, set())

    def test_importing_the_app_does_not_load_the_graph(self) -> None:
        code = ("import sys, app.main; "
                "sys.exit(', '.join(name for name in ('rfp_intake', 'rfp_response', 'markitdown', 'readability') if name in sys.modules) or 0)")
        # Las mismas rutas que esta suite (tests/__init__.py): `reporting`, `task_queue`, `agent`…
        environ = os.environ | {"PYTHONPATH": os.pathsep.join(filter(None, sys.path))}
        result = subprocess.run([sys.executable, "-c", code], cwd=SERVICE_ROOT, env=environ, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr[-500:])


class ImageAndComposeTests(unittest.TestCase):
    def test_the_worker_environment_is_the_allowlist_plus_the_model(self) -> None:
        names = {match.group(1) for line in service_block("worker") if (match := re.match(r"([A-Z][A-Z_]+): ", line))}
        self.assertEqual(names, {"REDIS_URL", "DATABASE_URL", "QDRANT_URL", "TZ"} | LLM_VARIABLES)
        self.assertNotIn("env_file:", service_block("worker"))

    def test_the_model_variables_are_optional_for_the_worker(self) -> None:
        for variable in LLM_VARIABLES | {"QDRANT_URL"}:
            with self.subTest(variable=variable):
                self.assertIn(f"{variable}: ${{{variable}:-}}", service_block("worker"))

    def test_the_worker_mounts(self) -> None:
        mounts = {line for line in service_block("worker") if line.startswith("- ./")}
        self.assertEqual(mounts, {
            "- ./services/task_queue:/app/api/task_queue:ro",
            "- ./services/job_runner:/app/api/job_runner:ro",
            "- ./services/telemetry:/app/api/telemetry:ro",
            "- ./services/api/app:/app/api/app:ro",
            "- ./data/pipelines/rfp_intake:/pipelines/rfp_intake:ro",
            "- ./data/pipelines/rfp_response:/pipelines/rfp_response:ro",
            "- ./data/pipelines/knowledge_index.py:/pipelines/knowledge_index.py:ro",
            "- ./data/pipelines/knowledge_rag.py:/pipelines/knowledge_rag.py:ro",
            "- ./packages/shared/nexova_shared:/packages/shared/nexova_shared:ro",
            # La única con escritura: el PDF subido y su Markdown. Nunca todo data/raw.
            "- ./data/raw/rfp:/data/raw/rfp",
            "- ./scripts/rfp_tickets.py:/scripts/rfp_tickets.py:ro",
        })

    def test_the_api_gets_the_uploads_folder_but_not_the_graph(self) -> None:
        self.assertIn("- ./data/raw/rfp:/data/raw/rfp", service_block("api"))
        for service in ("api", "ui", "flower"):
            with self.subTest(service=service):
                self.assertNotIn("rfp_intake", "\n".join(service_block(service)))
                self.assertNotIn("rfp_response", "\n".join(service_block(service)))

    def test_the_tokenizer_data_is_pinned_and_inside_the_image(self) -> None:
        self.assertRegex(DOCKERFILE, r"ADD --checksum=sha256:[0-9a-f]{64} \\\n\s+https://raw\.githubusercontent\.com/nltk/nltk_data/[0-9a-f]{40}/")
        self.assertIn("COPY --from=nltk-data /nltk_data /usr/local/share/nltk_data", DOCKERFILE)
        self.assertIn("NLTK_DATA=/usr/local/share/nltk_data", DOCKERFILE)

    def test_nothing_is_downloaded_at_run_time(self) -> None:
        for path in (item for directory in GRAPH_DIRS for item in directory.rglob("*.py")):
            with self.subTest(file=path.name):
                self.assertNotRegex(path.read_text(encoding="utf-8"), r"nltk\.download|urllib|requests\.")


class UploadedFilesTests(unittest.TestCase):
    def test_the_uploads_are_ignored_by_git(self) -> None:
        lines = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        self.assertIn("data/raw/rfp/", lines)


if __name__ == "__main__":
    unittest.main()
