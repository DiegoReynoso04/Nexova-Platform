"""Paso 1, sin LLM: el PDF se convierte a Markdown una vez y se parte en fragmentos.

Ningún agente lee el PDF. El Markdown se guarda junto a él (`data/raw/rfp/<ticket_id>.md`,
ignorado por git) y los fragmentos (`F1`, `F2`…) son las referencias con las que cada worker
recibe solo su parte y cada aspecto clave cita de dónde sale.
"""

from __future__ import annotations

import math
import os
import re
import warnings
from dataclasses import dataclass
from pathlib import Path

from .errors import ConversionError, EmptyDocumentError

# Lo que leen los agentes. Una RFP de 60.000 caracteres son unas 25 páginas; lo que pase de ahí se
# guarda entero, pero se avisa con una pregunta abierta en vez de recortarlo en silencio.
MAX_ANALYSED_CHARS = 60_000
# Estimación habitual para tokens; el gateway no publica su tokenizador ni su precio, así que no se
# calcula un coste en dinero.
CHARS_PER_TOKEN = 4
PARAGRAPH_GROUP_CHARS = 300
PREVIEW_CHARS = 160

_BULLET_GLYPH = re.compile(r"(?m)^[ \t]*(?:\(cid:\d+\)|[•▪●◦‣])[ \t]*")
_LOST_GLYPH = re.compile(r"\(cid:\d+\)")
_BLOCK_BOUNDARY = re.compile(r"\n{2,}|\n(?=- )")


@dataclass(frozen=True, slots=True)
class Fragment:
    id: str
    start: int
    end: int
    text: str

    @property
    def preview(self) -> str:
        line = " ".join(self.text.split())
        return line if len(line) <= PREVIEW_CHARS else line[: PREVIEW_CHARS - 1].rstrip() + "…"


@dataclass(frozen=True, slots=True)
class DocumentSize:
    chars: int
    words: int
    tokens_estimated: int


def clean_markdown(text: str) -> str:
    """Arregla lo que deja el conversor: viñetas como `(cid:127)`, saltos de página y líneas vacías."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x0c", "\n\n")
    text = _LOST_GLYPH.sub("", _BULLET_GLYPH.sub("- ", text))
    text = "\n".join(line.rstrip() for line in text.split("\n"))
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def convert_pdf(path: Path) -> str:
    """Markdown del PDF, limpio. Sin `str(error)` del conversor: puede citar el contenido."""
    if not path.is_file():
        raise ConversionError("the uploaded PDF is missing")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            from markitdown import MarkItDown  # noqa: PLC0415 (pesada: solo en el worker)
            from markitdown.converters import PdfConverter  # noqa: PLC0415

            # Solo el conversor de PDF: con todos, un PDF corrupto cae al de texto plano y sus bytes
            # en bruto llegarían al modelo como si fueran la RFP.
            converter = MarkItDown(enable_builtins=False, enable_plugins=False)
            converter.register_converter(PdfConverter())
            text = converter.convert_local(str(path)).text_content
    except Exception as error:
        if type(error).__name__ == "SoftTimeLimitExceeded":
            raise
        raise ConversionError(f"the PDF could not be converted ({type(error).__name__})") from None
    markdown = clean_markdown(text or "")
    if not any(character.isalpha() for character in markdown):
        raise EmptyDocumentError("the PDF has no extractable text")
    return markdown


def save_markdown(path: Path, markdown: str) -> None:
    partial = path.with_suffix(".md.part")
    partial.write_text(markdown, encoding="utf-8", newline="\n")
    os.replace(partial, path)


def measure(markdown: str) -> DocumentSize:
    return DocumentSize(len(markdown), len(markdown.split()), math.ceil(len(markdown) / CHARS_PER_TOKEN))


def split_fragments(markdown: str) -> list[Fragment]:
    """Fragmentos consecutivos: cada viñeta es uno; los párrafos cortos se agrupan con los que siguen.

    Una viñeta suele ser un servicio: aparte, cada departamento recibe la suya y no la de al lado.
    """
    blocks: list[tuple[int, int]] = []
    start = 0
    for match in [*_BLOCK_BOUNDARY.finditer(markdown), None]:
        end = match.start() if match else len(markdown)
        if markdown[start:end].strip():
            blocks.append((start, end))
        start = match.end() if match else end
    groups: list[tuple[int, int]] = []
    can_grow = False
    for start, end in blocks:
        is_bullet = markdown.startswith("- ", start)
        if can_grow and not is_bullet and groups[-1][1] - groups[-1][0] < PARAGRAPH_GROUP_CHARS:
            groups[-1] = (groups[-1][0], end)
        else:
            groups.append((start, end))
        can_grow = not is_bullet
    return [Fragment(f"F{index}", start, end, markdown[start:end]) for index, (start, end) in enumerate(groups, 1)]


def numbered(fragments: list[Fragment]) -> str:
    """Los fragmentos tal como los lee un agente."""
    return "\n\n".join(f"[{fragment.id}]\n{fragment.text}" for fragment in fragments)
