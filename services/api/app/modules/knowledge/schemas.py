"""Contrato de `POST /knowledge/query` (SPECS Parte K).

- Entrada: `{"question": str}`. Se quitan los espacios de los extremos; vacía o con más de
  `QUESTION_MAX_LENGTH` caracteres → 422. Un campo no previsto → 422 (`extra="forbid"`).
- Salida: `{"answer": str}` y nada más. Ni chunks, ni scores, ni payloads de Qdrant: esos
  solo van al log del servidor (`nexova.knowledge`).
"""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

# Una pregunta comercial cabe de sobra: la más larga de la eval (data/eval/test-queries.json)
# tiene 91 caracteres. El límite evita mandar al proveedor textos enormes por una sola consulta.
QUESTION_MAX_LENGTH = 500

Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=QUESTION_MAX_LENGTH)]


class KnowledgeQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: Question


class KnowledgeAnswer(BaseModel):
    """La respuesta en texto plano, con su lista «Fuentes:» al final (la escribe el modelo)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    answer: str
