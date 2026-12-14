"""Contrato de `POST /agent/query` (SPECS Parte L).

- Entrada: la misma que `POST /knowledge/query` (`KnowledgeQuestion`): `{"question": str}`, de 1 a
  500 caracteres tras quitar los espacios de los extremos y sin campos de más. La valida Pydantic
  con 422 antes de llegar al grafo.
- Salida: `{"answer": str, "run_id": str}`. `run_id` identifica la corrida y su trace
  (`python -m agent.cli show <run_id>`). Nunca chunks, scores ni la ruta del grafo: eso va al trace.
"""

from pydantic import BaseModel, ConfigDict

from app.modules.knowledge.schemas import KnowledgeQuestion

AgentQuestion = KnowledgeQuestion


class AgentAnswer(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    answer: str
    run_id: str
