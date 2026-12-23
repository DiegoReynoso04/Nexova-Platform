"""Evaluador de cumplimiento: las restricciones de negocio del BRIEFING del Hito 9 §5, en código.

Sin LLM: cada regla es una función con un `rule_id` estable que devuelve lo que incumple el texto.
Ante la duda, la regla falla: es mejor que una persona mire un borrador correcto a que uno que
incumple salga aprobado. Solo se aplican las reglas del departamento de la sección.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, replace

from app.modules.rfp.evaluation import ComplianceResult
from nexova_shared.rfp import DEPARTMENTS, Currency, DepartmentId
from rfp_intake.literal import figures, normalise, unsupported_figures

GUARANTEE_DAYS = 90
MIN_CLOSING_BUSINESS_DAYS = 15
SUPPORT_SLA_HOURS = 24
BUSINESS_DAYS_PER_WEEK = 5

# Clientes actuales de Nexova que no se pueden nombrar. Está vacía a propósito: ningún documento del
# repositorio ni del BRIEFING da un nombre y no se inventan. La completa Ventas. Mientras tanto, la
# regla detecta las fórmulas con las que se cita a un cliente, sea cual sea el nombre.
CURRENT_CLIENT_NAMES: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ComplianceInput:
    """Lo único que ve este evaluador."""

    department_id: DepartmentId
    text: str
    currency: Currency | None
    client_name: str | None
    # Textos de donde puede salir una cifra: el handoff del departamento y lo citado de la base de conocimiento.
    figure_sources: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Rule:
    rule_id: str
    check: Callable[[ComplianceInput], list[str]]
    departments: frozenset[DepartmentId] = frozenset(DepartmentId)


def _sentences(text: str) -> list[str]:
    """Frases ya normalizadas (minúsculas, sin tildes). El punto de «1.800» no corta."""
    parts = re.split(r"[.;!?](?=\s|$)|\n+", text)
    return [plain for part in parts if (plain := normalise(part))]


_NEGATION = re.compile(r"\b(?:no|sin|nunca|ningun[ao]?|jamas|tampoco)\b")


def _negated(sentence: str, position: int) -> bool:
    """Hay una negación en el mismo tramo (desde la última coma o dos puntos) antes de `position`."""
    clause = re.split(r"[,:]", sentence[:position])[-1]
    return bool(_NEGATION.search(clause))


# --- guarantee-90-days ----------------------------------------------------------------------------

_GUARANTEE = re.compile(r"\bgarant\w+")
_SATISFACTION = re.compile(r"\bsatisfac\w+")
_NINETY_DAYS = re.compile(r"\b(?:90|noventa)\s+dias\b")


def _guarantee(section: ComplianceInput) -> list[str]:
    for sentence in _sentences(section.text):
        guarantee, days = _GUARANTEE.search(sentence), _NINETY_DAYS.search(sentence)
        if guarantee and days and _SATISFACTION.search(sentence) and not _negated(sentence, guarantee.start()):
            return []
    return [f"Falta la garantía de satisfacción de {GUARANTEE_DAYS} días de Nexova. Inclúyela de forma explícita."]


# --- currency-by-hq -------------------------------------------------------------------------------

_CURRENCY_PATTERNS: dict[str, re.Pattern[str]] = {
    Currency.EUR.value: re.compile(r"€|\beur(?:os?)?\b"),
    Currency.USD.value: re.compile(r"\$|\busd\b|\bdolar(?:es)?\b|\bdollars?\b"),
    "GBP": re.compile(r"£|\bgbp\b|\blibras? esterlinas?\b"),
    "JPY": re.compile(r"¥|\bjpy\b|\byen(?:es)?\b"),
    "CHF": re.compile(r"\bchf\b|\bfrancos? suizos?\b"),
    "MXN": re.compile(r"\bmxn\b|\bpesos?\b"),
}


def mentioned_currencies(text: str) -> dict[str, str]:
    """Divisa → la frase donde aparece primero."""
    found: dict[str, str] = {}
    for sentence in _sentences(text):
        for code, pattern in _CURRENCY_PATTERNS.items():
            if code not in found and pattern.search(sentence):
                found[code] = sentence
    return found


def _currency(section: ComplianceInput) -> list[str]:
    found = mentioned_currencies(section.text)
    if section.currency is None:
        return [f"La sede del cliente no está confirmada y no hay moneda: quita {code} («{_short(sentence)}»)." for code, sentence in found.items()]
    expected = section.currency.value
    violations = [f"La propuesta va solo en {expected}; aparece {code} en «{_short(sentence)}». Quítalo, sin convertir importes."
                  for code, sentence in found.items() if code != expected]
    if expected not in found:
        violations.append(f"Di que el precio se cotiza en {expected}, la moneda de la sede del cliente.")
    return violations


# --- executive-search-min-15-days --------------------------------------------------------------------

_NUMBER = r"(?:\d+(?:[.,]\d+)?|un[ao]?|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|once|doce|trece|catorce|quince|veinte)"
_DURATION = re.compile(rf"\b({_NUMBER})(?:\s*(?:a|o|y|-|/)\s*{_NUMBER})?\s+(dias?|semanas?|horas?)\b(?:\s+(habiles|laborables|naturales))?")
_CLOSING = re.compile(r"\b(?:cierr\w*|cerr\w+|cubri\w*|cobertura|incorpora\w*|contrata\w*|coloca\w*|finaliza\w*|complet\w+|adjudica\w*)")
# Hitos intermedios que sí pueden ser más cortos: no son el cierre.
_MILESTONE = re.compile(r"\b(?:shortlist|terna|candidat\w+|informe\w*|entrevista\w*|reunion\w*|respuesta|garant\w+|consultoria|lanzamiento|inicio)\b")
_LESS_THAN = re.compile(r"\b(?:menos de|inferior(?:es)? a|antes de)(?: los| las)?\s*$")


def _business_days(number: str, unit: str, kind: str | None) -> float:
    amount = 1.0 if number in {"un", "una", "uno"} else float(next(iter(figures(number))))
    if unit.startswith("semana"):
        return amount * BUSINESS_DAYS_PER_WEEK
    if unit.startswith("hora"):
        return amount / 24 * BUSINESS_DAYS_PER_WEEK / 7
    # «Días» a secas se lee como hábiles: es la lectura que menos falsas alarmas da y la del BRIEFING.
    return amount * BUSINESS_DAYS_PER_WEEK / 7 if kind == "naturales" else amount


def _nearest(pattern: re.Pattern[str], sentence: str, start: int, end: int) -> float:
    gaps = [start - match.end() if match.end() <= start else match.start() - end for match in pattern.finditer(sentence)]
    return min((gap for gap in gaps if gap >= 0), default=float("inf"))


def _closing_time(section: ComplianceInput) -> list[str]:
    violations = []
    for sentence in _sentences(section.text):
        for match in _DURATION.finditer(sentence):
            days = _business_days(*match.group(1, 2, 3))
            too_short = days < MIN_CLOSING_BUSINESS_DAYS or (days == MIN_CLOSING_BUSINESS_DAYS and _LESS_THAN.search(sentence[:match.start()]))
            closing, milestone = (_nearest(pattern, sentence, *match.span()) for pattern in (_CLOSING, _MILESTONE))
            if too_short and closing < milestone and not _negated(sentence, match.start()):
                violations.append(f"No comprometas un cierre de menos de {MIN_CLOSING_BUSINESS_DAYS} días hábiles; aparece «{match.group(0)}» "
                                  f"en «{_short(sentence)}».")
    return violations


# --- support-sla-24h -----------------------------------------------------------------------------------

_RESPONSE = re.compile(r"\b(?:sla|respuesta|respond\w+)\b")
_SLA_HOURS = re.compile(r"\b(?:24|veinticuatro)\s*(?:h|hs|horas)\b(?!\s*(?:al dia|del dia|diarias|los|todos|,?\s*(?:7|siete) dias))")
_SLA_WINDOW = 80


def _support_sla(section: ComplianceInput) -> list[str]:
    for sentence in _sentences(section.text):
        for hours in _SLA_HOURS.finditer(sentence):
            if _nearest(_RESPONSE, sentence, *hours.span()) <= _SLA_WINDOW and not _negated(sentence, hours.start()):
                return []
    return [f"Falta el SLA de respuesta de {SUPPORT_SLA_HOURS} horas. Dilo de forma explícita: «SLA de respuesta de {SUPPORT_SLA_HOURS} horas»."]


# --- no-client-names -------------------------------------------------------------------------------------

# El punto solo vale dentro de una sigla («S.L.»): el de final de frase no es parte del nombre.
_PROPER_WORD = r"[A-ZÁÉÍÓÚÑ][\w&'-]*(?:\.\w+)*"
_PROPER = rf"{_PROPER_WORD}(?:\s+(?:de\s+|y\s+)?{_PROPER_WORD})*"
_REFERENCES = re.compile(
    rf"\b(?:client\w+|empresas?|compañías?|marcas?|organizaciones)\s+(?:nuestr\w+\s+|actuales\s+)*(?:como|tales como|entre ell[ao]s)\s+(?P<a>{_PROPER})"
    # Solo en presente o pasado: «trabajaremos con…» habla de este proyecto, no de una referencia.
    rf"|\b(?:trabajamos|trabajado|colaboramos|colaborado|ayudamos|ayudado|hicimos|logramos)\s+(?:\w+\s+){{0,3}}?(?:con|para|a)\s+(?P<b>{_PROPER})"
    rf"|\bcasos?\s+(?:de\s+éxito\s+)?(?:de|con|en)\s+(?P<c>{_PROPER})"
)


def _client_names(section: ComplianceInput, names: Sequence[str] | None = None) -> list[str]:
    own = normalise(section.client_name or "")
    owners = {normalise(department.owner) for department in DEPARTMENTS.values()}
    allowed = {"nexova", "nexova solutions"} | owners | ({own} if own else set())
    plain = f" {normalise(section.text)} "
    named = [name for name in (CURRENT_CLIENT_NAMES if names is None else names)
             if normalise(name) not in allowed and re.search(rf"(?<!\w){re.escape(normalise(name))}(?!\w)", plain)]
    for match in _REFERENCES.finditer(section.text):
        name = next(value for value in match.group("a", "b", "c") if value).strip(" .,'-")
        key = normalise(name).strip(" .")
        if not any(known.startswith(key) or key.startswith(known) for known in allowed) and name not in named:
            named.append(name)
    return [f"No nombres a clientes como referencia: quita «{name}» o anonimízalo («cliente del sector retail»)." for name in named]


# --- no-invented-figures ------------------------------------------------------------------------------------

# Las cifras del BRIEFING valen solo con su significado: «90 días», no «90 candidatos».
_BRIEFING_FIGURES: tuple[tuple[re.Pattern[str], frozenset[DepartmentId]], ...] = (
    (_NINETY_DAYS, frozenset(DepartmentId)),
    (re.compile(r"\b(?:15|quince)\s+dias\s+(?:habiles|laborables)\b"), frozenset({DepartmentId.SELECCION})),
    (_SLA_HOURS, frozenset({DepartmentId.SOPORTE})),
)


def _invented_figures(section: ComplianceInput) -> list[str]:
    violations = []
    for sentence in _sentences(section.text):
        rest = sentence
        for pattern, departments in _BRIEFING_FIGURES:
            if section.department_id in departments:
                rest = pattern.sub(" ", rest)
        for figure in sorted(unsupported_figures(rest, section.figure_sources)):
            violations.append(f"La cifra {figure} no está en los datos del cliente ni en una fuente citada: quítala de «{_short(sentence)}» "
                              "o déjala como pregunta abierta.")
    return violations


def _short(sentence: str, limit: int = 90) -> str:
    return sentence if len(sentence) <= limit else sentence[: limit - 1].rstrip() + "…"


RULES: tuple[Rule, ...] = (
    Rule("guarantee-90-days", _guarantee),
    Rule("currency-by-hq", _currency),
    Rule("executive-search-min-15-days", _closing_time, frozenset({DepartmentId.SELECCION})),
    Rule("support-sla-24h", _support_sla, frozenset({DepartmentId.SOPORTE})),
    Rule("no-client-names", _client_names),
    Rule("no-invented-figures", _invented_figures),
)


def rules_for(department_id: DepartmentId) -> Iterator[Rule]:
    return (rule for rule in RULES if department_id in rule.departments)


def evaluate_compliance(section: ComplianceInput) -> ComplianceResult:
    broken: list[str] = []
    violations: list[str] = []
    checked: list[str] = []
    for rule in rules_for(section.department_id):
        checked.append(rule.rule_id)
        if found := rule.check(section):
            broken.append(rule.rule_id)
            violations += found
    return ComplianceResult(passed=not broken, rule_ids=broken, violations=violations, checked_rule_ids=checked)


def is_safe_question(question: str, section: ComplianceInput) -> bool:
    """Una pregunta que propone el generador no puede colar una cifra, otra moneda, un cierre corto ni un cliente."""
    asked = replace(section, text=question)
    foreign = [code for code in mentioned_currencies(question) if section.currency is None or code != section.currency.value]
    return not (foreign or _closing_time(asked) or _client_names(asked) or _invented_figures(asked))
