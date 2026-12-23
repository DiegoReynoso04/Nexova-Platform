"""Consulta opcional a la base de conocimiento del Hito 7, con `knowledge_rag.retrieve()`.

Es una ayuda, no un requisito: sin ella, el borrador sale del handoff y del BRIEFING. El BRIEFING del
Hito 9 manda sobre esta base, así que se quitan los párrafos que lo contradicen o lo confunden: los
precios en otra moneda (los de la base están en USD) y las garantías distintas de la de 90 días.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from nexova_shared.rfp import Currency
from rfp_intake.literal import normalise

from .compliance import mentioned_currencies

TOP_K = 3
_PARAGRAPH = re.compile(r"\n\s*\n|\n(?=\s*(?:[-*]|\d+\.)\s)")
_GUARANTEE = re.compile(r"\bgaranti\w*")

Retriever = Callable[[str], list[Mapping]]


@dataclass(frozen=True, slots=True)
class Excerpt:
    citation: str
    text: str


def retrieve_from_knowledge_base(question: str) -> list[Mapping]:
    """La recuperación real. Importación diferida: compilar el grafo no pide Qdrant ni configuración."""
    import knowledge_rag  # noqa: PLC0415

    return [{"citation": knowledge_rag.citation(chunk), "text": chunk["text"]} for chunk in knowledge_rag.retrieve(question, k=TOP_K)]


def _usable(paragraph: str, currency: Currency | None) -> bool:
    foreign = any(currency is None or code != currency.value for code in mentioned_currencies(paragraph))
    return not foreign and not _GUARANTEE.search(normalise(paragraph))


def usable_excerpts(chunks: list[Mapping], currency: Currency | None) -> list[Excerpt]:
    excerpts = []
    for chunk in chunks:
        kept = [part.strip() for part in _PARAGRAPH.split(str(chunk["text"])) if part.strip() and _usable(part, currency)]
        if kept:
            excerpts.append(Excerpt(str(chunk["citation"]), "\n".join(kept)))
    return excerpts
