"""Lo que recibe un generador y lo que devuelve. Es la frontera entre departamentos.

`SectionOrder` sale del handoff y contiene solo lo de un departamento: ni las secciones de los
demás ni ninguna referencia al documento original.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.modules.rfp.handoff import HandoffPayload
from nexova_shared.rfp import Currency, DepartmentId
from pydantic import BaseModel, ConfigDict


@dataclass(frozen=True, slots=True)
class Aspect:
    label: str
    value: str

    def __str__(self) -> str:
        return f"{self.label}: {self.value}"


@dataclass(frozen=True, slots=True)
class SectionOrder:
    """El encargo de un departamento, y nada más."""

    department_id: DepartmentId
    owner: str
    client_name: str | None
    client_hq: str | None
    currency: Currency | None
    deadline: str | None
    budget_range: str | None
    key_aspects: tuple[Aspect, ...]
    open_questions: tuple[str, ...]

    def facts(self) -> tuple[str, ...]:
        """Los textos del handoff de donde puede salir una cifra."""
        known = (self.client_name, self.deadline, self.budget_range)
        return (*(value for value in known if value), *(aspect.value for aspect in self.key_aspects), *self.open_questions)


PENDING_TITLE = "Pendiente de confirmar:"


class Draft(BaseModel):
    """Un borrador terminado. Los evaluadores leen `body`; se guarda y se muestra `text`.

    Las preguntas van aparte porque las pone el código: el generador no podría corregirlas.
    """

    model_config = ConfigDict(frozen=True)

    body: str
    open_questions: list[str] = []
    # Citas de la base de conocimiento que el generador dice haber usado, y sus textos.
    sources: list[str] = []
    source_texts: list[str] = []

    @property
    def text(self) -> str:
        if not self.open_questions:
            return self.body
        return "\n".join([self.body, "", PENDING_TITLE, *(f"- {question}" for question in self.open_questions)])


def section_orders(payload: HandoffPayload) -> list[SectionOrder]:
    """Un encargo por departamento activo del handoff, y solo esos."""
    metadata = payload.metadata
    return [
        SectionOrder(
            department_id=department.department_id,
            owner=department.owner,
            client_name=metadata.client_name,
            client_hq=metadata.client_hq,
            currency=metadata.currency,
            deadline=metadata.deadline,
            budget_range=metadata.budget_range,
            key_aspects=tuple(Aspect(aspect.label, aspect.value) for aspect in department.key_aspects),
            open_questions=tuple(department.open_questions),
        )
        for department in payload.departments
    ]
