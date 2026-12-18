"""El estado que viaja entre los nodos: solo lo que algún nodo posterior necesita.

Cada worker recibe por `Send` su propio estado (`WorkerState`), que no contiene el documento ni los
fragmentos de otro departamento. Los dos campos con reductor son los que escriben varios nodos.
"""

from __future__ import annotations

import operator
from typing import Annotated, Required, TypedDict

from .classify import Classification
from .documents import DocumentSize, Fragment
from .metadata import Metadata
from .orchestrate import Assignment, Unmapped
from .synthesize import Synthesis
from .conflicts import Disagreement
from .workers import DepartmentFindings, WorkOrder


class RfpState(TypedDict, total=False):
    ticket_id: Required[str]
    # Lo que leen los agentes (hasta `documents.MAX_ANALYSED_CHARS`); el Markdown entero está en disco.
    text: str
    fragments: list[Fragment]
    size: DocumentSize
    classification: Classification
    metadata: Metadata
    readability: dict[str, float] | None
    readability_note: str | None
    assignments: list[Assignment]
    unmapped_requests: list[Unmapped]
    findings: Annotated[list[DepartmentFindings], operator.add]
    open_questions: Annotated[list[str], operator.add]
    conflicts: list[Disagreement]
    synthesis: Synthesis
    outcome: str


class WorkerState(TypedDict):
    order: WorkOrder
