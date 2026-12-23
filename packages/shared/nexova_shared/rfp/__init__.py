"""Recepción y enrutamiento de RFPs (Hito 9): vocabulario y reglas compartidos.

Contexto: docs/rfp/design.es.md y docs/rfp/response-design.es.md.
"""

from .rules import ALLOWED_TRANSITIONS, INITIAL_STATUS, InvalidTransitionError, currency_for, validate_transition
from .vocabulary import (
    CURRENCY_BY_HQ,
    DEPARTMENTS,
    MAX_ITERATIONS,
    OTHER_ASPECT,
    OTHER_ASPECT_LABEL,
    Aspect,
    ClientHq,
    Currency,
    Department,
    DepartmentId,
    FailureCause,
    HandoffStatus,
    PipelineName,
    PipelineState,
    ResponseHandoffStatus,
    RunOutcome,
    SectionStatus,
    TicketStatus,
)

__all__ = [
    "ALLOWED_TRANSITIONS",
    "CURRENCY_BY_HQ",
    "DEPARTMENTS",
    "INITIAL_STATUS",
    "MAX_ITERATIONS",
    "OTHER_ASPECT",
    "OTHER_ASPECT_LABEL",
    "Aspect",
    "ClientHq",
    "Currency",
    "Department",
    "DepartmentId",
    "FailureCause",
    "HandoffStatus",
    "InvalidTransitionError",
    "PipelineName",
    "PipelineState",
    "ResponseHandoffStatus",
    "RunOutcome",
    "SectionStatus",
    "TicketStatus",
    "currency_for",
    "validate_transition",
]
