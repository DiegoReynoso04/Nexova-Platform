"""Evaluador de pertinencia: ¿el borrador responde a cada aspecto clave del handoff?

El modelo señala dónde se trata cada aspecto, con una cita literal. El código decide: un aspecto
está cubierto solo si la cita está en el borrador y el borrador contiene las cifras del aspecto. El
modelo a veces junta varias frases del texto en una cita: se comprueba cada una.
"""

from __future__ import annotations

import re

from app.modules.rfp.evaluation import RelevanceResult
from nexova_shared.rfp import DepartmentId
from pydantic import BaseModel, ConfigDict, Field
from rfp_intake.literal import appears, unsupported_figures
from rfp_intake.llm import COMMON_RULES, Model, ask, document_block

from .section import Aspect

MIN_QUOTE_WORDS = 3

SYSTEM = f"""\
Revisas si la sección de una propuesta comercial responde a lo que pide el cliente. Recibes una lista de aspectos, cada uno con \
su id, y el texto de la sección. No valoras el estilo ni el precio: solo si cada aspecto está tratado.

Un aspecto está cubierto si la sección lo aborda de forma concreta: lo asume, lo explica o dice cómo se resolverá. Recoger el mismo \
dato, aunque sea en media frase o con otras palabras, ya es cubrirlo. No lo está si la sección no habla de él o lo contradice.

Devuelve un elemento por aspecto:
{{"aspects": [{{"id": "A1", "covered": true|false, "quote": "una sola frase de la sección donde se trata, copiada tal cual; \
vacía si no está cubierto"}}]}}

{COMMON_RULES}"""


class _Verdict(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    covered: bool = Field(strict=True)
    quote: str | None = None


class RelevanceOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    aspects: list[_Verdict] = Field(max_length=60)


def agent_name(department_id: DepartmentId) -> str:
    return f"relevance_{department_id.value}"


def _is_quoted(quote: str, text: str) -> bool:
    """Todas las frases de la cita están en el texto, tal cual."""
    parts = [part for part in re.split(r"(?<=[.;!?])\s+|\s*(?:…|\.\.\.|\n)\s*", quote.strip()) if part.strip(" .")]
    return bool(parts) and all(appears(part, text) for part in parts)


def _is_covered(aspect: Aspect, verdict: _Verdict | None, text: str) -> bool:
    if verdict is None or not verdict.covered or len((verdict.quote or "").split()) < MIN_QUOTE_WORDS:
        return False
    return _is_quoted(verdict.quote or "", text) and not unsupported_figures(aspect.value, [text])


def evaluate_relevance(model: Model, department_id: DepartmentId, text: str, aspects: tuple[Aspect, ...]) -> RelevanceResult:
    if not aspects:  # la RFP no concreta nada para este departamento: lo que falta ya son preguntas abiertas
        return RelevanceResult(passed=True, missing_aspects=[])
    listed = "\n".join(f"A{number}. {aspect}" for number, aspect in enumerate(aspects, 1))
    output = ask(model, agent_name(department_id), SYSTEM, f"Aspectos que pide el cliente:\n{document_block(listed)}\n\n"
                 f"Sección de la propuesta:\n{document_block(text)}", RelevanceOutput)
    verdicts = {verdict.id.strip().upper(): verdict for verdict in output.aspects}
    missing = [str(aspect) for number, aspect in enumerate(aspects, 1) if not _is_covered(aspect, verdicts.get(f"A{number}"), text)]
    return RelevanceResult(passed=not missing, missing_aspects=missing)
