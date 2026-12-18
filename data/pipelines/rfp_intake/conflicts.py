"""Contradicciones entre departamentos, o con los metadatos, detectadas en código sobre datos estructurados.

Se listan; no se resuelven: quién tiene razón lo decide Ventas con el cliente. Para no dar falsas
alarmas, solo se comparan cifras de la misma clase (una fecha con una fecha, un plazo con un plazo)
y no hay conflicto si una cita contiene las cifras de la otra.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from itertools import combinations

from nexova_shared.rfp import DEPARTMENTS, Currency
from pydantic import BaseModel, ConfigDict

from .literal import figures, normalise
from .metadata import Metadata
from .workers import SHARED_FACTS, DepartmentFindings

METADATA_SOURCE = "Datos generales de la RFP"
HEADQUARTERS_SOURCE = "Sede del cliente"
_MONTHS = (
    "enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre|octubre|noviembre|diciembre|ene|abr|ago|dic|"
    "january|february|march|april|may|june|july|august|september|october|november|december|jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec"
)
_DATE = re.compile(rf"\b(?:{_MONTHS})\b|\b\d{{1,4}}[-/]\d{{1,2}}(?:[-/]\d{{1,4}})?\b")
_PERIOD = re.compile(r"\b(?:dias?|semanas?|mes(?:es)?|days?|weeks?|months?)\b")
_CURRENCIES = {
    Currency.EUR: re.compile(r"€|\beur(?:os?)?\b"),
    Currency.USD: re.compile(r"\$|\busd\b|\bd[o]l+ar(?:es|s)?\b"),
}


class Side(BaseModel):
    model_config = ConfigDict(frozen=True)

    source: str
    value: str


class Disagreement(BaseModel):
    model_config = ConfigDict(frozen=True)

    topic: str
    description: str
    values: list[Side]


@dataclass(frozen=True, slots=True)
class _Claim:
    source: str
    quote: str


def _kinds(quote: str) -> set[str]:
    plain = normalise(quote)
    kinds = {name for name, pattern in (("date", _DATE), ("period", _PERIOD)) if pattern.search(plain)}
    return kinds or {"amount"}


def _contradict(first: _Claim, second: _Claim) -> bool:
    one, other = figures(first.quote), figures(second.quote)
    return bool(one and other and _kinds(first.quote) & _kinds(second.quote)) and not (one <= other or other <= one)


def _claims(fact: str, metadata: Metadata, findings: list[DepartmentFindings]) -> list[_Claim]:
    claims = [_Claim(DEPARTMENTS[item.department_id].name, found.quote) for item in findings for found in item.facts if found.fact == fact]
    general = {"plazo_de_la_propuesta": metadata.deadline, "presupuesto": metadata.budget_range}.get(fact)
    return [*([_Claim(METADATA_SOURCE, general)] if general else []), *claims]


def mentioned_currencies(text: str) -> set[Currency]:
    plain = normalise(text)
    return {currency for currency, pattern in _CURRENCIES.items() if pattern.search(plain)}


def find_conflicts(metadata: Metadata, findings: list[DepartmentFindings]) -> list[Disagreement]:
    found: list[Disagreement] = []
    for fact, label in SHARED_FACTS.items():
        clashing: list[_Claim] = []
        for first, second in combinations(_claims(fact, metadata, findings), 2):
            if _contradict(first, second):
                clashing += [claim for claim in (first, second) if claim not in clashing]
        if clashing:
            found.append(Disagreement(
                topic=label,
                description=f"{label}: el documento da datos distintos según el apartado. Hay que confirmarlo con el cliente.",
                values=[Side(source=claim.source, value=claim.quote) for claim in clashing],
            ))
    other_currency = [claim for claim in _claims("presupuesto", metadata, findings)
                      if metadata.currency and mentioned_currencies(claim.quote) and metadata.currency not in mentioned_currencies(claim.quote)]
    if other_currency:
        found.append(Disagreement(
            topic="Moneda",
            description="El presupuesto del documento está en una moneda distinta de la que corresponde por la sede del cliente.",
            values=[Side(source=HEADQUARTERS_SOURCE, value=f"{metadata.client_hq}: {metadata.currency}"),
                    *(Side(source=claim.source, value=claim.quote) for claim in other_currency)],
        ))
    return found
