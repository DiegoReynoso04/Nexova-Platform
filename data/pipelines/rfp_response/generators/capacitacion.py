"""Generador de `capacitacion` (Corporate Training): qué programa, para quién y en qué formato."""

from __future__ import annotations

from nexova_shared.rfp import DepartmentId
from rfp_intake.llm import Model

from ..section import Draft
from .common import SectionBrief, system_prompt, write_section

DEPARTMENT = DepartmentId.CAPACITACION
AGENT = "generate_capacitacion"
POLICY_QUESTION = "¿Qué programas de formación corporativa ofrece Nexova, con qué duración, modalidad y precio?"

SYSTEM = system_prompt(
    """\
Escribes la sección de FORMACIÓN de una propuesta comercial de Nexova. Son programas para personas que el cliente ya tiene en plantilla. \
Cuentas qué programa se propone, para cuántas personas, con qué duración o periodicidad y en qué modalidad.""",
    """\
- Incluye una frase con la «garantía de satisfacción de Nexova de 90 días». Es la única garantía que puedes mencionar.
- La duración y la modalidad (presencial, en línea o mixta) solo si están en los datos. Un formato trimestral es periodicidad, no modalidad.
- Un programa de los extractos es una opción que Nexova ofrece, no algo que el cliente haya pedido: preséntalo como opción.""",
)


def generate(model: Model, brief: SectionBrief) -> Draft:
    return write_section(model, AGENT, SYSTEM, brief)
