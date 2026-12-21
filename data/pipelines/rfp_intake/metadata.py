"""Paso 3: los metadatos de la RFP. El modelo propone; el código comprueba cada dato contra el texto.

- El cliente, la referencia, el plazo y el presupuesto tienen que estar escritos en el documento.
- La sede es España, Miami (cualquier sede en EE. UU.) o ninguna, con una cita del documento.
- La moneda no la decide el modelo: sale de la sede (`nexova_shared.rfp.currency_for`, BRIEFING §5).
- Lo que no se puede confirmar queda a `None` con una pregunta abierta. Nada se rellena.
"""

from __future__ import annotations

from nexova_shared.rfp import ClientHq, Currency, currency_for
from pydantic import BaseModel, ConfigDict, Field

from .literal import appears, unique, unsupported_figures
from .llm import COMMON_RULES, Model, ask, document_block

AGENT = "extract_metadata"
NAME_MAX_LENGTH = 255
MAX_ITEMS = 12

QUESTIONS = {
    "client_name": "¿Qué empresa hace la solicitud? El documento no lo deja claro.",
    "client_hq": "¿Dónde tiene su sede el cliente, en España o en EE. UU.? Sin ese dato no se puede fijar la moneda de la propuesta.",
    "services_requested": "¿Qué servicios pide el cliente? El documento no los concreta.",
    "deadline": "¿Para cuándo necesita el cliente la propuesta? El documento no da una fecha.",
    "budget_range": "¿Con qué presupuesto cuenta el cliente? El documento no lo indica.",
    "figures": "Parte del alcance extraído tenía una cifra que no está en el documento y se ha descartado: hay que revisar el alcance a mano.",
}

SYSTEM = f"""\
Extraes los metadatos de una solicitud de propuesta recibida por Nexova. Copia los datos tal como están escritos; no los \
interpretes ni los completes. Un dato que no esté en el documento es null (o una lista vacía).

Devuelve un objeto con estas claves:
- "client_name": la empresa que pide la propuesta, con el nombre exacto del documento.
- "rfp_reference": el número o código de referencia de la solicitud, si lo tiene.
- "client_hq": "España" si la sede del cliente está en España; "Miami" si está en Miami o en cualquier lugar de EE. UU.; null si \
está en otro país o no se dice.
- "client_hq_evidence": la frase literal del documento que dice dónde está la sede.
- "deadline": la frase literal con la fecha límite para presentar la propuesta; si no la hay, la frase literal con la fecha para \
la que el cliente quiere el servicio.
- "budget_range": la cita literal del presupuesto o del rango de precio del cliente.
- "services_requested": lista con cada servicio que pide, en una frase corta en español.
- "scope": lista con los datos de alcance (cantidades, perfiles, horarios, duración), una frase corta por dato, en español.

{COMMON_RULES}"""


class MetadataOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    client_name: str | None = None
    rfp_reference: str | None = None
    client_hq: str | None = None
    client_hq_evidence: str | None = None
    deadline: str | None = None
    budget_range: str | None = None
    services_requested: list[str] = Field(default=[], max_length=40)
    scope: list[str] = Field(default=[], max_length=40)


class Metadata(BaseModel):
    """Los metadatos confirmados. Los comparten todos los workers."""

    model_config = ConfigDict(frozen=True)

    rfp_id: str | None = None
    client_name: str | None = None
    client_hq: ClientHq | None = None
    currency: Currency | None = None
    services_requested: list[str] = []
    scope: list[str] = []
    deadline: str | None = None
    budget_range: str | None = None


def _quoted(value: str | None, text: str, max_length: int | None = None) -> str | None:
    """El valor, si el documento lo dice con esas palabras."""
    clean = " ".join((value or "").split())
    if not appears(clean, text) or (max_length is not None and len(clean) > max_length):
        return None
    return clean


def _headquarters(output: MetadataOutput, text: str) -> ClientHq | None:
    if output.client_hq not in {hq.value for hq in ClientHq} or not appears(output.client_hq_evidence, text):
        return None
    return ClientHq(output.client_hq)


def _supported(items: list[str], text: str) -> tuple[list[str], bool]:
    kept = [item for item in unique(items) if not unsupported_figures(item, [text])]
    return kept[:MAX_ITEMS], len(kept) < len(unique(items))


def extract_metadata(model: Model, text: str) -> tuple[Metadata, list[str]]:
    """Los metadatos y las preguntas abiertas de lo que falta o no se pudo confirmar."""
    output = ask(model, AGENT, SYSTEM, document_block(text), MetadataOutput)
    services, dropped_service = _supported(output.services_requested, text)
    scope, dropped_scope = _supported(output.scope, text)
    client_hq = _headquarters(output, text)
    metadata = Metadata(
        rfp_id=_quoted(output.rfp_reference, text, NAME_MAX_LENGTH),
        client_name=_quoted(output.client_name, text, NAME_MAX_LENGTH),
        client_hq=client_hq,
        currency=currency_for(client_hq),
        services_requested=services,
        scope=scope,
        deadline=_quoted(output.deadline, text),
        budget_range=_quoted(output.budget_range, text),
    )
    questions = [QUESTIONS[name] for name in ("client_name", "client_hq", "services_requested", "deadline", "budget_range")
                 if not getattr(metadata, name)]
    if dropped_service or dropped_scope:
        questions.append(QUESTIONS["figures"])
    return metadata, questions
