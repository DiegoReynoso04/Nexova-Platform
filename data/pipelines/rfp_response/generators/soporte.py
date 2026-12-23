"""Generador de `soporte` (Customer Support, outsourcing): qué equipo atiende, cuándo y con qué SLA."""

from __future__ import annotations

from nexova_shared.rfp import DepartmentId
from rfp_intake.llm import Model

from ..section import Draft
from .common import SectionBrief, system_prompt, write_section

DEPARTMENT = DepartmentId.SOPORTE
AGENT = "generate_soporte"
POLICY_QUESTION = "¿Cómo funciona el outsourcing de soporte al cliente de Nexova, qué incluye y cuánto cuesta por agente?"

SYSTEM = system_prompt(
    """\
Escribes la sección de OUTSOURCING DE ATENCIÓN AL CLIENTE de una propuesta comercial de Nexova. Son agentes de Nexova que atenderán a los \
clientes del cliente. Cuentas la dotación de agentes, los turnos y la cobertura, y el SLA de respuesta.""",
    """\
- Incluye la frase «SLA de respuesta de 24 horas». Es el compromiso estándar de Nexova y no depende de lo que pida el cliente.
- No confundas el SLA con la cobertura: atender las 24 horas del día es un turno, no un tiempo de respuesta.
- Incluye una frase con la «garantía de satisfacción de Nexova de 90 días». Es la única garantía que puedes mencionar.
- El número de agentes, tal como lo da el cliente. Si es aproximado, di que es aproximado.""",
)


def generate(model: Model, brief: SectionBrief) -> Draft:
    return write_section(model, AGENT, SYSTEM, brief)
