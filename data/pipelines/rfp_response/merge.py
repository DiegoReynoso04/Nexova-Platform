"""Junta los tres evaluadores en un `EvaluationResult` y escribe el feedback, sin LLM.

El feedback nombra cada regla o aspecto que falló: es lo que el generador tiene que corregir.
"""

from __future__ import annotations

from app.modules.rfp.evaluation import ComplianceResult, EvaluationResult, ReadabilityResult, RelevanceResult
from nexova_shared.rfp import DepartmentId


def feedback(readability: ReadabilityResult, relevance: RelevanceResult, compliance: ComplianceResult) -> str:
    points = list(compliance.violations)
    points += [f"No cubre «{aspect}». Trátalo de forma concreta, con sus mismas cifras." for aspect in relevance.missing_aspects]
    if not readability.passed:
        points.append(f"Legibilidad: {readability.details}")
    return "\n".join(f"- {point}" for point in points)


def merge_evaluation(department_id: DepartmentId, readability: ReadabilityResult, relevance: RelevanceResult,
                     compliance: ComplianceResult) -> EvaluationResult:
    return EvaluationResult(
        department_id=department_id,
        readability=readability,
        relevance=relevance,
        compliance=compliance,
        overall_pass=readability.passed and relevance.passed and compliance.passed,
        feedback_for_generator=feedback(readability, relevance, compliance),
    )
