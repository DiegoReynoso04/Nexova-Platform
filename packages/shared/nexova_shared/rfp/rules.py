"""Reglas de la recepción de RFPs: transiciones de estado y moneda por sede."""

from collections.abc import Mapping
from types import MappingProxyType
from typing import Final

from .vocabulary import CURRENCY_BY_HQ, ClientHq, Currency, TicketStatus

INITIAL_STATUS: Final = TicketStatus.ANALIZANDO
# En la Parte 1, `descartado` y `analisis_completo` son finales.
ALLOWED_TRANSITIONS: Final[Mapping[TicketStatus, frozenset[TicketStatus]]] = MappingProxyType({
    TicketStatus.ANALIZANDO: frozenset({TicketStatus.DESCARTADO, TicketStatus.ANALISIS_COMPLETO}),
    TicketStatus.DESCARTADO: frozenset(),
    TicketStatus.ANALISIS_COMPLETO: frozenset(),
})


class InvalidTransitionError(ValueError):
    """El ticket no puede pasar de un estado al otro."""


def validate_transition(current: str, new: str) -> TicketStatus:
    """El estado nuevo, si la transición existe. Un estado desconocido también es un error."""
    try:
        origin, target = TicketStatus(current), TicketStatus(new)
    except ValueError:
        raise InvalidTransitionError(f"unknown ticket status in {current!r} -> {new!r}") from None
    if target not in ALLOWED_TRANSITIONS[origin]:
        raise InvalidTransitionError(f"a ticket cannot go from {origin.value} to {target.value}")
    return target


def currency_for(client_hq: ClientHq | str | None) -> Currency | None:
    """EUR con sede en España, USD en Miami/EE. UU. Sin sede confirmada no hay moneda."""
    return None if client_hq is None else CURRENCY_BY_HQ[ClientHq(client_hq)]
