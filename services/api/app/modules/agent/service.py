"""La puerta de la API al agente: el runner de `services/agent`, construido una vez en `create_app`.

`build_runner` compila el grafo (con su `InMemorySaver`) sin importar `knowledge_rag`: la API
arranca sin la configuración del RAG y solo las consultas responden 503, como en `/knowledge/query`.
Los fallos se traducen con `app.modules.knowledge.service.unavailable`: mismas cinco causas, mismo
503 y mismo registro en `core/errors.py`.
"""

from agent.runner import AgentRunner, build_runner

from app.core.config import Settings


def build_agent_runner(settings: Settings) -> AgentRunner:
    """El grafo compilado del agente, con los traces en `settings.agent_traces_dir`."""
    return build_runner(settings.agent_traces_dir)
