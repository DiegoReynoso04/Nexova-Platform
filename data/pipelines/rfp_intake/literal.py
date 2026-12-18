"""Comprobaciones literales contra el texto de la RFP: la regla «no inventes datos», en código.

Una cifra vale si está en el texto, en número o en palabra («doce» y «twelve» son 12). La
equivalencia es una tabla fija, no una interpretación. El uno queda fuera a propósito: en
español y en inglés es también un artículo («un programa», «one of our teams»).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

_NUMBER = re.compile(r"\d+(?:[.,:/]\d+)*")
_THOUSANDS = re.compile(r"\d{1,3}(?:[.,]\d{3})+")
_WORD = re.compile(r"[a-z]+")
_NUMBER_WORDS = {
    "dos": "2", "tres": "3", "cuatro": "4", "cinco": "5", "seis": "6", "siete": "7", "ocho": "8", "nueve": "9", "diez": "10",
    "once": "11", "doce": "12", "trece": "13", "catorce": "14", "quince": "15", "veinte": "20", "treinta": "30", "cuarenta": "40",
    "cincuenta": "50", "sesenta": "60", "setenta": "70", "ochenta": "80", "noventa": "90", "cien": "100", "mil": "1000",
    "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10",
    "eleven": "11", "twelve": "12", "thirteen": "13", "fourteen": "14", "fifteen": "15", "twenty": "20", "thirty": "30",
    "forty": "40", "fifty": "50", "sixty": "60", "seventy": "70", "eighty": "80", "ninety": "90", "hundred": "100", "thousand": "1000",
}
_PUNCTUATION = str.maketrans({"“": '"', "”": '"', "«": '"', "»": '"', "’": "'", "‘": "'", "–": "-", "—": "-", "\u00a0": " "})


def normalise(text: str) -> str:
    """Minúsculas, sin tildes, con comillas y guiones simples y un solo espacio entre palabras."""
    decomposed = unicodedata.normalize("NFKD", text.translate(_PUNCTUATION))
    plain = "".join(character for character in decomposed if not unicodedata.combining(character))
    return " ".join(plain.casefold().split())


def appears(quote: str | None, text: str) -> bool:
    """`quote` está en `text`, sin contar mayúsculas, tildes ni saltos de línea."""
    needle = normalise(quote or "")
    return bool(needle) and needle in normalise(text)


def _parts(token: str) -> list[str]:
    return [part for part in re.split(r"[.,:/]", token) if part]


def _canonical(token: str) -> str:
    if _THOUSANDS.fullmatch(token):
        return re.sub(r"[.,]", "", token)
    return token.replace(",", ".")


def figures(text: str) -> set[str]:
    """Las cifras de `text`: «1.200» y «1,200» son 1200; «3,5» es 3.5; «doce» es 12."""
    plain = normalise(text)
    found = {_canonical(token) for token in _NUMBER.findall(plain)}
    return found | {_NUMBER_WORDS[word] for word in _WORD.findall(plain) if word in _NUMBER_WORDS}


def unsupported_figures(text: str, sources: Iterable[str]) -> set[str]:
    """Las cifras de `text` que no están en ninguna fuente. «24/7» vale también por «24» y «7»."""
    available: set[str] = set()
    for source in sources:
        for token in figures(source):
            available.add(token)
            if "/" in token or ":" in token:
                available.update(_parts(token))
    return {token for token in figures(text)
            if token not in available and not (("/" in token or ":" in token) and set(_parts(token)) <= available)}


def unique(items: Iterable[str]) -> list[str]:
    """Sin repetidos (tampoco con otras mayúsculas o tildes), en orden y sin vacíos."""
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        text = " ".join(item.split())
        key = normalise(text).strip(" .¿?¡!")
        if key and key not in seen:
            seen.add(key)
            result.append(text)
    return result
