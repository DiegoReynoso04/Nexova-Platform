"""`EvaluationResult`: el resultado de evaluar la sección de un departamento (Hito 9, Parte 2).

La forma es la del ticket. Lo escribe el pipeline (`data/pipelines/rfp_response`), se guarda en
`evaluation_results` y lo leen la API y la Parte 3. En JSON la clave es `pass`; en Python, `passed`.
Reglas y umbrales: docs/rfp/response-design.es.md §4.
"""

from __future__ import annotations

from typing import Any

from nexova_shared.rfp import DepartmentId
from pydantic import BaseModel, ConfigDict, Field


class _Result(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", populate_by_name=True)


class ReadabilityResult(_Result):
    passed: bool = Field(alias="pass")
    # `None`: el texto es demasiado corto para la fórmula. Entonces no pasa, y `details` lo dice.
    score: float | None
    details: str


class RelevanceResult(_Result):
    passed: bool = Field(alias="pass")
    # Lo que pide la RFP y el borrador no cubre: «Etiqueta: dato».
    missing_aspects: list[str]


class ComplianceResult(_Result):
    passed: bool = Field(alias="pass")
    # Las reglas incumplidas (BRIEFING §5), con su identificador estable.
    rule_ids: list[str]
    # Una frase por incumplimiento, con lo que hay que cambiar.
    violations: list[str]
    checked_rule_ids: list[str]


class EvaluationResult(_Result):
    department_id: DepartmentId
    readability: ReadabilityResult
    relevance: RelevanceResult
    compliance: ComplianceResult
    overall_pass: bool
    # Vacío si pasa. Lo escribe el código a partir de lo que falló, nunca un modelo.
    feedback_for_generator: str

    def document(self) -> dict[str, Any]:
        """El JSON que se guarda."""
        return self.model_dump(mode="json", by_alias=True)
