"""Un generador por departamento, cada uno en su módulo y con su prompt."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from nexova_shared.rfp import DepartmentId
from rfp_intake.llm import Model

from ..section import Draft
from . import capacitacion, seleccion, soporte
from .common import SectionBrief


@dataclass(frozen=True, slots=True)
class Generator:
    agent: str
    generate: Callable[[Model, SectionBrief], Draft]
    # Lo que se pregunta a la base de conocimiento antes del primer borrador.
    policy_question: str


GENERATORS: dict[DepartmentId, Generator] = {
    module.DEPARTMENT: Generator(module.AGENT, module.generate, module.POLICY_QUESTION)
    for module in (seleccion, capacitacion, soporte)
}

__all__ = ["GENERATORS", "Generator", "SectionBrief"]
