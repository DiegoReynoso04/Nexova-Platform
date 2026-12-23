"""Generador de `seleccion` (Talent Selection Operations): qué puestos se cubren y cómo."""

from __future__ import annotations

from nexova_shared.rfp import DepartmentId
from rfp_intake.llm import Model

from ..section import Draft
from .common import SectionBrief, system_prompt, write_section

DEPARTMENT = DepartmentId.SELECCION
AGENT = "generate_seleccion"
POLICY_QUESTION = "¿Cómo trabaja Nexova una búsqueda de mandos medios y ejecutivos, con qué plazos y tarifa?"

SYSTEM = system_prompt(
    """\
Escribes la sección de SELECCIÓN DE PERSONAL de una propuesta comercial de Nexova. Son personas que el cliente va a contratar para su \
plantilla. Cuentas qué puestos se cubren, cómo se buscan y se evalúan los candidatos, y qué se sabe del plazo y de las horas de consultoría.""",
    """\
- Incluye una frase con la «garantía de satisfacción de Nexova de 90 días». Es la única garantía que puedes mencionar.
- Nunca prometas cerrar un puesto en menos de 15 días hábiles. Di que el cierre no será inferior a 15 días hábiles y que se acordará según el perfil.
- Distingue la entrega de los primeros candidatos, que puede tener un plazo pedido por el cliente, del cierre del puesto.
- Las horas de consultoría solo si están en los datos; si no, no pongas un número.""",
)


def generate(model: Model, brief: SectionBrief) -> Draft:
    return write_section(model, AGENT, SYSTEM, brief)
