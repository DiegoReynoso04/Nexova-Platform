"""Paso 6: un worker por departamento activo, en paralelo, cada uno con su propio prompt.

Un worker recibe los metadatos compartidos (cliente, sede, moneda, plazo, presupuesto), los
servicios que se le piden y **sus** fragmentos: ni el documento entero ni lo de otro departamento.

La validación es determinista. Cada aspecto cita fragmentos que el worker recibió y cada cifra está
en ellos; si no, el aspecto no se guarda y queda una pregunta abierta, **sin repetir la cifra**. Lo
que el departamento necesita y la RFP no dice también es una pregunta abierta.
"""

from __future__ import annotations

from dataclasses import dataclass

from nexova_shared.rfp import DEPARTMENTS, OTHER_ASPECT, OTHER_ASPECT_LABEL, Department, DepartmentId
from pydantic import BaseModel, ConfigDict, Field

from .documents import Fragment, numbered
from .literal import appears, figures, unique, unsupported_figures
from .llm import COMMON_RULES, Model, ask, document_block

MAX_OTHER_ASPECTS = 4
MAX_QUESTIONS = 8
# Hechos que varios departamentos pueden leer en sus fragmentos y que deberían coincidir: con ellos se
# detectan las contradicciones (`conflicts.py`). Las cantidades propias de cada uno no entran.
SHARED_FACTS = {
    "fecha_de_inicio": "Fecha de inicio",
    "plazo_de_la_propuesta": "Plazo de la propuesta",
    "presupuesto": "Presupuesto",
}

_FOCUS: dict[DepartmentId, str] = {
    DepartmentId.SELECCION: """\
Analizas la parte de SELECCIÓN DE PERSONAL: personas que el cliente quiere contratar para su propia plantilla.
- "roles": cuántos puestos y de qué perfil, un aspecto por perfil si el documento los separa.
- "tiempo_de_cierre": plazos para presentar candidatos o cubrir los puestos.
- "horas_de_consultoria": solo si el documento las menciona. No las estimes: eso lo hará el departamento.""",
    DepartmentId.CAPACITACION: """\
Analizas la parte de FORMACIÓN: programas para personas que el cliente ya tiene.
- "programas": temas o programas que pide.
- "participantes": cuántas personas se van a formar y quiénes son.
- "duracion": duración, calendario o periodicidad.
- "modalidad": presencial, en línea o mixta, solo si el documento lo dice. Un «formato trimestral» es duración, no modalidad.""",
    DepartmentId.SOPORTE: """\
Analizas la parte de OUTSOURCING DE ATENCIÓN AL CLIENTE: agentes de Nexova que atenderán a los clientes del cliente.
- "agentes": cuántos agentes pide.
- "turnos": horarios, días y cobertura.
- "sla": tiempos de respuesta o niveles de servicio que exige. Una queja de que hoy se responde tarde no es un SLA.""",
}


def agent_name(department_id: DepartmentId) -> str:
    return f"worker_{department_id.value}"


def system_prompt(department: Department) -> str:
    facts = ", ".join(f'"{name}"' for name in SHARED_FACTS)
    return f"""\
Trabajas para el departamento {department.name} de Nexova. Lees los fragmentos de una solicitud de propuesta que le tocan y sacas \
los datos que necesita para preparar su parte: {department.contribution.lower()}.
{_FOCUS[department.id]}
- "{OTHER_ASPECT}": cualquier otro dato útil para este departamento (máximo {MAX_OTHER_ASPECTS}).

Reglas:
- Cada dato lleva los ids de los fragmentos donde está. Si el documento no dice algo, no lo pongas: haz una pregunta abierta.
- Copia las cifras como están en el documento. No calcules, no estimes y no conviertas.
- Las preguntas abiertas son para el cliente, concretas y sin sugerir cifras ni respuestas.

Devuelve:
{{"key_aspects": [{{"aspect": "uno de los nombres de arriba", "value": "el dato, en una frase corta", "source_ids": ["F1"]}}],
 "open_questions": [{{"aspect": "el nombre del aspecto que falta", "question": "¿...?"}}],
 "facts": [{{"fact": "uno de {facts}", "quote": "cita literal del fragmento", "source_id": "F1"}}]}}
En "facts" pon solo lo que tus fragmentos digan de esos tres hechos; si no dicen nada, una lista vacía.

{COMMON_RULES}"""


class _Aspect(BaseModel):
    model_config = ConfigDict(extra="ignore")

    aspect: str
    value: str = Field(min_length=1, max_length=600)
    source_ids: list[str] = Field(default=[], max_length=200)


class _Question(BaseModel):
    model_config = ConfigDict(extra="ignore")

    aspect: str | None = None
    question: str = Field(min_length=1, max_length=600)


class _Fact(BaseModel):
    model_config = ConfigDict(extra="ignore")

    fact: str
    quote: str = Field(min_length=1, max_length=600)
    source_id: str = ""


class WorkerOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    key_aspects: list[_Aspect] = Field(max_length=40)
    open_questions: list[_Question] = Field(default=[], max_length=40)
    facts: list[_Fact] = Field(default=[], max_length=20)


class SharedMetadata(BaseModel):
    """Lo que comparten todos los workers. Ni el alcance ni los servicios de los demás."""

    model_config = ConfigDict(frozen=True)

    client_name: str | None
    client_hq: str | None
    currency: str | None
    deadline: str | None
    budget_range: str | None


class Finding(BaseModel):
    model_config = ConfigDict(frozen=True)

    aspect: str
    label: str
    value: str
    source_ids: list[str]


class Fact(BaseModel):
    """Una cita literal sobre un hecho compartido."""

    model_config = ConfigDict(frozen=True)

    fact: str
    quote: str


class DepartmentFindings(BaseModel):
    model_config = ConfigDict(frozen=True)

    department_id: DepartmentId
    key_aspects: list[Finding]
    open_questions: list[str]
    facts: list[Fact]


@dataclass(frozen=True, slots=True)
class WorkOrder:
    """Todo lo que recibe un worker, y nada más."""

    department_id: DepartmentId
    services: list[str]
    metadata: SharedMetadata
    fragments: list[Fragment]


def unconfirmed_question(label: str) -> str:
    """Sin la cifra: repetirla aquí sería hacerla pasar por un dato del cliente."""
    return f"{label}: el análisis propuso un dato que no se puede confirmar en el documento. Hay que preguntárselo al cliente."


def _label(department: Department, aspect: str) -> tuple[str, str]:
    known = department.aspect(aspect.strip())
    return (known.key, known.label) if known else (OTHER_ASPECT, OTHER_ASPECT_LABEL)


def validate_findings(output: WorkerOutput, order: WorkOrder) -> DepartmentFindings:
    department = DEPARTMENTS[order.department_id]
    texts = {fragment.id: fragment.text for fragment in order.fragments}
    findings: list[Finding] = []
    rejected: list[str] = []
    for item in output.key_aspects:
        key, label = _label(department, item.aspect)
        value = " ".join(item.value.split())
        source_ids = [identifier for identifier in texts if identifier in {source.strip("[] ") for source in item.source_ids}]
        if not source_ids or unsupported_figures(value, [texts[identifier] for identifier in source_ids]):
            # La cita puede apuntar al fragmento equivocado: vale el que sí tiene todas las cifras.
            source_ids = [identifier for identifier, text in texts.items()
                          if figures(value) and not unsupported_figures(value, [text])]
        if not source_ids:
            rejected.append(unconfirmed_question(label))
        elif key != OTHER_ASPECT or sum(finding.aspect == OTHER_ASPECT for finding in findings) < MAX_OTHER_ASPECTS:
            findings.append(Finding(aspect=key, label=label, value=value, source_ids=source_ids))
    asked = {_label(department, question.aspect or "")[0] for question in output.open_questions}
    questions = [" ".join(question.question.split()) for question in output.open_questions
                 if not unsupported_figures(question.question, texts.values())]
    questions = unique([*questions, *rejected])[:MAX_QUESTIONS]
    for aspect in department.aspects:
        values = [finding.value for finding in findings if finding.aspect == aspect.key]
        missing = not values or (aspect.needs_figure and not any(figures(value) for value in values))
        if missing and aspect.key not in asked:
            questions.append(aspect.missing_question)
    return DepartmentFindings(
        department_id=order.department_id,
        key_aspects=findings,
        open_questions=unique(questions),
        facts=[Fact(fact=fact.fact, quote=" ".join(fact.quote.split())) for fact in output.facts
               if fact.fact in SHARED_FACTS and any(appears(fact.quote, text) for text in texts.values())],
    )


def run_worker(model: Model, order: WorkOrder) -> DepartmentFindings:
    department = DEPARTMENTS[order.department_id]
    known = "\n".join(f"- {name}: {value}" for name, value in (
        ("Cliente", order.metadata.client_name),
        ("Sede", order.metadata.client_hq),
        ("Moneda de la propuesta", order.metadata.currency),
        ("Plazo", order.metadata.deadline),
        ("Presupuesto", order.metadata.budget_range),
    ) if value) or "- Sin datos confirmados."
    services = "\n".join(f"- {service}" for service in order.services)
    user = f"Datos compartidos de la solicitud:\n{known}\n\nServicios que se te piden:\n{services}\n\n{document_block(numbered(order.fragments))}"
    return validate_findings(ask(model, agent_name(order.department_id), system_prompt(department), user, WorkerOutput), order)
