"""Infraestructura del RAG (Hito 7, Fase 1): comprobaciones estáticas de Compose, dependencias y `.env.example`.

- El servicio `qdrant` usa la imagen oficial sin root, fijada por versión y digest, con la
  misma minor que `qdrant-client`; solo publica el 6333 en `127.0.0.1`, sin `env_file`.
- La API no depende de Qdrant para arrancar (sin `depends_on: qdrant`).
- Las variables del RAG llegan solo a `api` (su `env_file`): ni `ui`, ni `flower` ni `qdrant` las
  declaran. El `worker` recibe las cuatro del modelo (Hito 9: pipeline de RFPs), nunca las de
  Qdrant ni las de la consulta; su lista exacta la fija `test_rfp_architecture.py`.
- `.env.example` declara sus nombres comentados y sin valores secretos.

Lo que entra de `data/` en la imagen de la API lo sigue fijando `test_reporting_architecture.py`.
Ver `docs/rag/analysis.md` §4 (A, D y E).
"""

import re
import tomllib
import unittest

from .support import REPO_ROOT, SERVICE_ROOT

COMPOSE = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
ENV_EXAMPLE = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
RAG_VARIABLES = (
    "LLM_BASE_URL",
    "LLM_API_KEY",
    "EMBEDDING_MODEL",
    "GENERATION_MODEL",
    "QDRANT_URL",
    "RAG_TOP_K",
    "RAG_MIN_SCORE",
)
# Una sola imagen, la oficial sin root, fijada por versión y digest (como Redis).
QDRANT_IMAGE = re.compile(
    r"^qdrant/qdrant:v(?P<major>\d+)\.(?P<minor>\d+)\.(?P<patch>\d+)-unprivileged@sha256:[0-9a-f]{64}$"
)


def service_block(name: str) -> str:
    """El texto de un servicio de Compose: desde `  name:` hasta el siguiente servicio o clave raíz."""
    match = re.search(rf"^  {re.escape(name)}:\n(?P<body>(?:(?:    .*|\s*)\n)+)", COMPOSE, re.MULTILINE)
    if match is None:
        raise AssertionError(f"no service {name!r} in docker-compose.yml")
    return match.group("body")


def setting_lines(block: str) -> list[str]:
    """Las líneas que no son comentarios (los comentarios de Compose pueden nombrar cualquier variable)."""
    return [line for line in block.splitlines() if line.strip() and not line.lstrip().startswith("#")]


def locked_version(name: str) -> str:
    lock = tomllib.loads((SERVICE_ROOT / "uv.lock").read_text(encoding="utf-8"))
    return next(package["version"] for package in lock["package"] if package["name"] == name)


class QdrantServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.qdrant = setting_lines(service_block("qdrant"))

    def image(self) -> re.Match[str]:
        images = [line.split("image:", 1)[1].strip() for line in self.qdrant if line.strip().startswith("image:")]
        self.assertEqual(len(images), 1)
        match = QDRANT_IMAGE.match(images[0])
        self.assertIsNotNone(match, images[0])
        assert match is not None
        return match

    def test_image_is_the_unprivileged_one_pinned_by_version_and_digest(self) -> None:
        self.image()

    def test_image_minor_matches_the_client(self) -> None:
        image = self.image()
        client_major, client_minor, _ = locked_version("qdrant-client").split(".")
        self.assertEqual((image["major"], image["minor"]), (client_major, client_minor))
        pyproject = tomllib.loads((SERVICE_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertIn(f"qdrant-client>={client_major}.{client_minor},<{client_major}.{int(client_minor) + 1}",
                      pyproject["project"]["dependencies"])

    def test_only_the_rest_port_on_localhost(self) -> None:
        ports = [line.strip() for line in self.qdrant if re.match(r"^\s+- \"[\d.:]+\"$", line)]
        self.assertEqual(ports, ['- "127.0.0.1:6333:6333"'])
        self.assertNotIn("6334", "\n".join(self.qdrant))

    def test_no_env_file_and_only_the_telemetry_switch(self) -> None:
        text = "\n".join(self.qdrant)
        self.assertNotIn("env_file", text)
        self.assertIn('QDRANT__TELEMETRY_DISABLED: "true"', text)
        for variable in RAG_VARIABLES:
            with self.subTest(variable=variable):
                self.assertNotIn(variable, text)

    def test_named_volume_and_healthcheck(self) -> None:
        text = "\n".join(self.qdrant)
        self.assertIn("- qdrant-data:/qdrant/storage", text)
        self.assertIn("/readyz", text)
        self.assertRegex(COMPOSE, r"(?m)^volumes:\n(?:.*\n)*?  qdrant-data:$")


class RagVariablesIsolationTests(unittest.TestCase):
    def test_the_api_gets_them_through_its_env_file_and_does_not_wait_for_qdrant(self) -> None:
        api = "\n".join(setting_lines(service_block("api")))
        self.assertIn("env_file:", api)
        self.assertNotIn("qdrant", api)

    def test_ui_and_flower_never_declare_them_and_the_worker_only_the_model_ones(self) -> None:
        retrieval = ("QDRANT_URL", "RAG_TOP_K", "RAG_MIN_SCORE")
        for service, forbidden in (("ui", RAG_VARIABLES), ("flower", RAG_VARIABLES), ("worker", retrieval)):
            text = "\n".join(setting_lines(service_block(service)))
            with self.subTest(service=service):
                self.assertNotIn("env_file", text)
                for variable in forbidden:
                    self.assertNotIn(variable, text)


class EnvExampleTests(unittest.TestCase):
    def test_every_variable_is_declared_commented_out(self) -> None:
        for variable in RAG_VARIABLES:
            with self.subTest(variable=variable):
                self.assertRegex(ENV_EXAMPLE, rf"(?m)^# {variable}=")
                self.assertNotRegex(ENV_EXAMPLE, rf"(?m)^{variable}=")

    def test_no_secret_or_model_value(self) -> None:
        for variable in ("LLM_BASE_URL", "LLM_API_KEY", "EMBEDDING_MODEL", "GENERATION_MODEL", "RAG_MIN_SCORE"):
            with self.subTest(variable=variable):
                self.assertRegex(ENV_EXAMPLE, rf"(?m)^# {variable}=$")


class DependencyTests(unittest.TestCase):
    def test_both_sdks_are_api_dependencies_with_a_bounded_range(self) -> None:
        dependencies = tomllib.loads((SERVICE_ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["dependencies"]
        for name in ("openai", "qdrant-client"):
            major, minor, _ = locked_version(name).split(".")
            with self.subTest(name=name):
                self.assertIn(f"{name}>={major}.{minor},<{major}.{int(minor) + 1}", dependencies)

    def test_both_sdks_are_in_the_api_image(self) -> None:
        requirements = (SERVICE_ROOT / "requirements.txt").read_text(encoding="utf-8")
        for name in ("openai", "qdrant-client"):
            with self.subTest(name=name):
                self.assertRegex(requirements, rf"(?m)^{name}=={re.escape(locked_version(name))} \\$")


if __name__ == "__main__":
    unittest.main()
