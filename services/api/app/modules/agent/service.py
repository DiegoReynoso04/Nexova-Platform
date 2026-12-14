"""La puerta de la API al agente: el runner de `services/agent`, construido una vez en `create_app`.

`build_runner` compila el grafo (con su `InMemorySaver`) sin importar `knowledge_rag`: la API
arranca sin la configuración del RAG y solo las consultas responden 503, como en `/knowledge/query`.
Los fallos se traducen con `app.modules.knowledge.service.unavailable`: mismas cinco causas, mismo
503 y mismo registro en `core/errors.py`.

Parte 2 (herramientas fuera del RAG): transporte en proceso. Las tools reciben los lectores de
`readers.py` sobre las **mismas instancias** que sirven `GET /api/incidents` (el `IncidentRepository`
de `app.state`) y `GET /inventory/products` (el motor de `app.state`); solo exponen lecturas. No hay
token que pasar: la llamada no sale del proceso y `POST /agent/query` ya exige el mismo Bearer, de
cualquier rol, que esas dos rutas (`docs/agent/tools-analysis.md` §3).
"""

from agent import router
from agent.runner import AgentRunner, build_runner
from sqlalchemy.engine import Engine

from app.core.config import Settings
from app.modules.agent.readers import IncidentRepositoryReader, InventoryServiceReader
from app.modules.incident_manager.repository import IncidentRepository


def build_agent_runner(settings: Settings, incident_repository: IncidentRepository, inventory_engine: Engine, *,
                       route_model: router.RouteModel = router.llm_route_model) -> AgentRunner:
    """El grafo compilado del agente, con los traces en `settings.agent_traces_dir` y los lectores
    de solo lectura sobre el gestor de incidencias y el inventario de la app."""
    return build_runner(settings.agent_traces_dir, route_model=route_model,
                        incidents=IncidentRepositoryReader(incident_repository),
                        inventory=InventoryServiceReader(inventory_engine))
