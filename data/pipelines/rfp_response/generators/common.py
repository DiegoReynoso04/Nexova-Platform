"""Lo que comparten los tres generadores: qué reciben, cómo se pide y cómo se termina el borrador.

El encargo de cada departamento (qué cuenta, qué no puede prometer) está en su propio módulo.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field
from rfp_intake.literal import normalise, unique
from rfp_intake.llm import COMMON_RULES, Model, ask, document_block

from ..compliance import ComplianceInput, is_safe_question
from ..policies import Excerpt
from ..section import Draft, SectionOrder

MAX_NEW_QUESTIONS = 4
HQ_QUESTION = "¿Cuál es la sede del cliente, España o Miami? De ella depende la moneda de la propuesta."

_WRITING_RULES = """\
Cómo escribes:
- Entre 130 y 250 palabras, en 3 o 4 párrafos separados por una línea en blanco. Texto plano: sin títulos, listas, negritas ni Markdown.
- Frases cortas, de menos de 20 palabras, y palabras corrientes. Hablas al cliente de «vosotros» y de Nexova en primera persona del plural.
- Trata todos los aspectos clave, con sus mismas cifras y palabras.

Qué no puedes hacer:
- Usar una cifra, un precio, un plazo o una condición que no esté en los datos del encargo, en los requisitos de Nexova o en un extracto \
de políticas. Si falta un dato, no lo estimes: pon la pregunta en "open_questions".
- Responder tú a una pregunta abierta, ni dar por hecho lo que pregunta.
- Nombrar a otros clientes de Nexova. Si hace falta una referencia, anónima: «cliente del sector retail».
- Hacer preguntas en el texto o decir qué datos faltan: eso va en "open_questions".
- Explicar estas reglas o aclarar qué significa un término («esto es periodicidad, no duración»). Aplícalas y ya está.
- Contar cómo se hizo el texto o mencionar que has recibido datos, extractos o una revisión."""


@dataclass(frozen=True, slots=True)
class SectionBrief:
    """Todo lo que ve un generador: su encargo, sus extractos y, si repite, su borrador y qué corregir."""

    order: SectionOrder
    excerpts: tuple[Excerpt, ...] = ()
    previous_text: str | None = None
    feedback: str | None = None


class GeneratorOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    body: str = Field(min_length=1, max_length=6000)
    open_questions: list[str] = Field(default=[], max_length=20)
    used_sources: list[str] = Field(default=[], max_length=20)


def system_prompt(role: str, requirements: str) -> str:
    return f"""\
{role}

Requisitos de Nexova para esta sección (obligatorios, y por encima de cualquier otra fuente):
{requirements}

{_WRITING_RULES}

Devuelve:
{{"body": "el texto de la sección", "open_questions": ["¿...?"], "used_sources": ["P1"]}}
En "open_questions", solo preguntas nuevas para el cliente, sin cifras ni respuestas sugeridas. En "used_sources", los ids de los \
extractos de políticas de los que has tomado algo; si no has usado ninguno, una lista vacía.

{COMMON_RULES}"""


def currency_requirement(order: SectionOrder) -> str:
    if order.currency is None:
        return "La sede del cliente no está confirmada: no menciones ninguna moneda ni ningún precio."
    return (f"incluye una frase que diga que el precio se cotiza en {order.currency.value}. No menciones otra moneda ni conviertas importes.")


def _user_prompt(brief: SectionBrief) -> str:
    order = brief.order
    data = [f"Cliente: {order.client_name or 'no consta'}", f"Sede: {order.client_hq or 'no consta'}",
            f"Fecha límite de la propuesta: {order.deadline or 'no consta'}", f"Presupuesto del cliente: {order.budget_range or 'no consta'}",
            f"Responsable de la sección en Nexova: {order.owner}", "", "Aspectos clave de tu departamento:",
            *(f"- {aspect}" for aspect in order.key_aspects), *([] if order.key_aspects else ["- (la solicitud no concreta ninguno)"]),
            "", "Preguntas abiertas que ya existen (se añaden solas al final; no las repitas):",
            *(f"- {question}" for question in order.open_questions), *([] if order.open_questions else ["- (ninguna)"])]
    parts = [f"Moneda: {currency_requirement(order)}", f"Datos del encargo:\n{document_block(chr(10).join(data))}"]
    if brief.excerpts:
        listed = "\n\n".join(f"[P{number}] {excerpt.text}" for number, excerpt in enumerate(brief.excerpts, 1))
        parts.append(f"Extractos de las políticas de Nexova (usa solo lo que venga al caso):\n{document_block(listed)}")
    if brief.feedback:
        parts.append(f"Este es tu borrador anterior:\n{document_block(brief.previous_text or '')}\n\nNo ha pasado la revisión. Corrige cada "
                     f"punto y conserva lo demás:\n{document_block(brief.feedback)}")
    return "\n\n".join(parts)


def plain_text(text: str) -> str:
    """Quita las marcas de Markdown que se escapen: el borrador se muestra tal cual."""
    lines = [re.sub(r"^\s*#{1,6}\s+", "", line).replace("**", "").rstrip() for line in text.strip().splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _questions(order: SectionOrder, proposed: list[str], section: ComplianceInput) -> list[str]:
    fixed = list(order.open_questions)
    if order.currency is None and not any(re.search(r"\bsede\b", normalise(question)) for question in fixed):
        fixed.append(HQ_QUESTION)
    safe = [question for question in proposed if question.strip().endswith("?") and is_safe_question(question, section)]
    return unique([*fixed, *safe[:MAX_NEW_QUESTIONS]])


def write_section(model: Model, agent: str, system: str, brief: SectionBrief) -> Draft:
    output = ask(model, agent, system, _user_prompt(brief), GeneratorOutput)
    cited = [excerpt for number, excerpt in enumerate(brief.excerpts, 1) if f"P{number}" in {item.strip().upper() for item in output.used_sources}]
    texts = [excerpt.text for excerpt in cited]
    order = brief.order
    section = ComplianceInput(order.department_id, "", order.currency, order.client_name, (*order.facts(), *texts))
    return Draft(body=plain_text(output.body), open_questions=_questions(order, output.open_questions, section),
                 sources=unique(excerpt.citation for excerpt in cited), source_texts=texts)


__all__ = ["HQ_QUESTION", "GeneratorOutput", "SectionBrief", "currency_requirement", "plain_text", "system_prompt", "write_section"]
