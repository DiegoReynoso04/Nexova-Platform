"""Vocabulario de la recepción de RFPs (Hito 9): departamentos, estados, sedes y causas de fallo.

Fuente única para la API (`services/api/app/modules/rfp`), el pipeline
(`data/pipelines/rfp_intake`) y la cola. Los departamentos, sus responsables, los
estados de negocio y la regla de moneda son los del BRIEFING del Hito 9 (§2.1, §2.3 y
§5); el estado técnico y las causas de fallo son decisiones de implementación
(`docs/rfp/analysis.es.md` §3 E).

Los estados de la Parte 1 se guardan en `rfp_tickets.status` y los de la Parte 2, en
`rfp_tickets.response_status`: la primera columna tiene un `CHECK` cerrado en una base con datos
y la Parte 2 solo puede añadir (`docs/rfp/response-analysis.es.md` §2 C). Los de la Parte 3 no están.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Final


class DepartmentId(StrEnum):
    SELECCION = "seleccion"
    CAPACITACION = "capacitacion"
    SOPORTE = "soporte"


@dataclass(frozen=True, slots=True)
class Aspect:
    """Un aspecto clave que el departamento aporta a la propuesta.

    `missing_question`: la pregunta abierta que se registra si la RFP no lo dice.
    `needs_figure`: es el volumen del servicio, así que sin una cifra sigue abierto.
    """

    key: str
    label: str
    missing_question: str
    needs_figure: bool = False


@dataclass(frozen=True, slots=True)
class Department:
    id: DepartmentId
    name: str
    owner: str
    contribution: str
    aspects: tuple[Aspect, ...]

    def aspect(self, key: str) -> Aspect | None:
        return next((aspect for aspect in self.aspects if aspect.key == key), None)


# Aspecto libre, común a los tres: información útil para el departamento que no es ninguno
# de los suyos (criterios de evaluación, perfil de los participantes, idioma…).
OTHER_ASPECT: Final = "otros"
OTHER_ASPECT_LABEL: Final = "Otros datos"

# BRIEFING §2.1: identificador, departamento, responsable y qué aporta a la propuesta.
DEPARTMENTS: Final[Mapping[DepartmentId, Department]] = MappingProxyType({
    DepartmentId.SELECCION: Department(
        id=DepartmentId.SELECCION,
        name="Talent Selection Operations",
        owner="Javier Almeida",
        contribution="Roles a cubrir, tiempo estimado de cierre y horas de consultoría necesarias",
        aspects=(
            Aspect("roles", "Roles a cubrir", "¿Cuántos puestos hay que cubrir y de qué perfil?", needs_figure=True),
            Aspect("tiempo_de_cierre", "Tiempo de cierre", "¿Qué plazo espera el cliente para cubrir los puestos?"),
            Aspect("horas_de_consultoria", "Horas de consultoría",
                   "La RFP no indica horas de consultoría: ¿cuántas estima Selección para este alcance?"),
        ),
    ),
    DepartmentId.CAPACITACION: Department(
        id=DepartmentId.CAPACITACION,
        name="Corporate Training",
        owner="Elena Vargas",
        contribution="Programas de formación aplicables, duración y modalidad",
        aspects=(
            Aspect("programas", "Programas de formación", "¿Qué programas o temas de formación pide el cliente?"),
            Aspect("participantes", "Participantes", "¿Cuántas personas recibirán la formación?", needs_figure=True),
            Aspect("duracion", "Duración", "¿Qué duración o calendario espera el cliente para la formación?"),
            Aspect("modalidad", "Modalidad", "¿La formación debe ser presencial, en línea o mixta?"),
        ),
    ),
    DepartmentId.SOPORTE: Department(
        id=DepartmentId.SOPORTE,
        name="Customer Support (outsourcing)",
        owner="Roberto Díaz",
        contribution="Dotación de agentes, turnos y SLA de respuesta comprometido",
        aspects=(
            Aspect("agentes", "Dotación de agentes", "¿Cuántos agentes de soporte necesita el cliente?", needs_figure=True),
            Aspect("turnos", "Turnos", "¿Qué horario o turnos de cobertura necesita el cliente?"),
            Aspect("sla", "SLA de respuesta", "¿Qué tiempo de respuesta (SLA) espera el cliente?"),
        ),
    ),
})


class TicketStatus(StrEnum):
    """Estado de negocio del ticket (BRIEFING §2.3, Partes 1 y 2). `en_evaluacion`, sin tilde como los demás."""

    ANALIZANDO = "analizando"
    DESCARTADO = "descartado"
    ANALISIS_COMPLETO = "analisis_completo"
    GENERANDO_BORRADOR = "generando_borrador"
    EN_EVALUACION = "en_evaluacion"
    NEEDS_HUMAN_REVIEW = "needs_human_review"


# Qué estados guarda cada columna de `rfp_tickets`.
INTAKE_STATUSES: Final = (TicketStatus.ANALIZANDO, TicketStatus.DESCARTADO, TicketStatus.ANALISIS_COMPLETO)
RESPONSE_STATUSES: Final = (TicketStatus.GENERANDO_BORRADOR, TicketStatus.EN_EVALUACION, TicketStatus.NEEDS_HUMAN_REVIEW)


class SectionStatus(StrEnum):
    """Estado de la sección de un departamento en el ciclo generador-evaluador."""

    GENERATING = "generating"
    EVALUATING = "evaluating"
    PASSED = "passed"
    NEEDS_HUMAN_REVIEW = "needs_human_review"


# Cuántos borradores puede escribir un generador antes de pedir una revisión humana. El BRIEFING §3
# espera menos de 2 de media: 3 deja dos correcciones y no gasta más en una sección que no converge.
MAX_ITERATIONS: Final = 3


class PipelineName(StrEnum):
    """A qué pipeline pertenece una corrida de `rfp_pipeline_runs`."""

    INTAKE = "rfp_intake"
    RESPONSE = "rfp_response"


class PipelineState(StrEnum):
    """Estado técnico del pipeline que trabaja en el ticket (el de recepción o el de respuesta). Sin valor si no hay ninguno."""

    QUEUED = "queued"
    RUNNING = "running"
    FAILED = "failed"


class RunOutcome(StrEnum):
    """Cómo acabó una corrida del pipeline (`rfp_pipeline_runs`)."""

    COMPLETED = "completed"
    DISCARDED = "discarded"
    FAILED = "failed"


class HandoffStatus(StrEnum):
    """El paso a la Parte 2: `pending` al terminar el análisis; `consumed` lo pone la Parte 2."""

    PENDING = "pending"
    CONSUMED = "consumed"


class ResponseHandoffStatus(StrEnum):
    """El paso a la Parte 3: `ready` al terminar la evaluación; `consumed` lo pondrá la Parte 3."""

    READY = "ready"
    CONSUMED = "consumed"


class ClientHq(StrEnum):
    """Sede del cliente (BRIEFING §2.3 y §5). `Miami` cubre cualquier sede en EE. UU."""

    SPAIN = "España"
    MIAMI = "Miami"


class Currency(StrEnum):
    EUR = "EUR"
    USD = "USD"


# BRIEFING §5: la moneda sale de la sede del cliente. Nunca la decide un modelo.
CURRENCY_BY_HQ: Final[Mapping[ClientHq, Currency]] = MappingProxyType(
    {ClientHq.SPAIN: Currency.EUR, ClientHq.MIAMI: Currency.USD}
)


class FailureCause(StrEnum):
    """Por qué falló el pipeline de un ticket: cerrado, sin texto de la excepción original."""

    RATE_LIMITED = "rate_limited"
    TIMEOUT = "timeout"
    LLM_UNAVAILABLE = "llm_unavailable"
    INVALID_AGENT_OUTPUT = "invalid_agent_output"
    CONVERSION = "conversion"
    EMPTY_DOCUMENT = "empty_document"
    CONFIG = "config"
    STORAGE = "storage"
    TIME_LIMIT = "time_limit"
    STALE = "stale"
    INTERNAL = "internal"
