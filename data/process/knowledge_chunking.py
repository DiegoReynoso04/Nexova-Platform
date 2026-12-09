"""Chunking puro de la base de conocimiento de ventas (Hito 7, RAG).

Texto Markdown de un documento de `docs/company-knowledge-base/` → lista de
`Chunk` con su `section`. Solo librería estándar y sin E/S: leer los archivos,
calcular embeddings y escribir en Qdrant es cosa de
`data/pipelines/knowledge_index.py`. Diseño en `docs/rag/analysis.md` §3 y en
`docs/rag/rag-design.md`.

**Por qué no basta con los encabezados.** Los cuatro documentos solo tienen el
`#` del título: partir por encabezados daría un chunk por documento. La unidad
semántica está en otras marcas, que el documento ya trae:

- **Bloque**: líneas separadas por una línea en blanco.
- **Ítem numerado** (`1. Nombre: cuerpo`): una unidad; título = «Nombre».
- **Bloque etiquetado** (`Etiqueta:` y debajo, sin línea en blanco, una lista
  `- …`): un párrafo más; una unidad con todas sus condiciones, y su título
  («Etiqueta») sale de la regla del párrafo.
- **Entrada** (una sola línea que termina en «:»):
  - seguida de una lista `- …`, se une a ella y le da el título;
  - seguida de ítems numerados, se antepone a **cada** ítem (contexto común).
- **Cierre de una lista numerada** (el párrafo justo después del último ítem):
  se añade a **cada** ítem, porque habla de todos.
- **Objeción** (bloque que empieza por comillas): la objeción y su respuesta,
  juntas; título = la objeción, sin las comillas.
- **Párrafo que empieza por un demostrativo** («Estos tiempos…»): es una
  condición del bloque anterior y se une a él. Así nunca se separa una regla de
  su condición.
- **Cualquier otro párrafo**: una unidad; título = sus primeras palabras
  literales, hasta el primer signo de puntuación de cláusula.

`section` = el título `#` del documento + « › » + el título literal de la
unidad. Nunca un título inventado. El texto de cada chunk son las líneas del
documento tal cual, en orden.
"""

import re
from dataclasses import dataclass

SECTION_SEPARATOR = " › "
MAX_TITLE_LENGTH = 120

_HEADING = re.compile(r"^#\s+(?P<title>\S.*)$")
_NUMBERED_ITEM = re.compile(r"^\d+\.\s+(?P<body>\S.*)$")
_BULLET = re.compile(r"^-\s+\S")
_QUOTES = "\"“”«»"
# Determinantes y pronombres demostrativos con los que una frase retoma lo
# anterior («Estos tiempos son promedios…»).
_DEMONSTRATIVES = ("este", "esta", "estos", "estas", "esto", "dicho", "dicha", "dichos", "dichas")
_CLAUSE_END = re.compile(r"[,;:(.]")


class ChunkingError(ValueError):
    """El documento no tiene la forma esperada (sin título `#` o sin contenido)."""


@dataclass(frozen=True)
class Chunk:
    """Un fragmento del documento: posición, ruta de títulos y texto literal."""

    chunk_index: int
    section: str
    text: str


@dataclass(frozen=True)
class _Block:
    kind: str  # "lead" | "item" | "list" | "quote" | "paragraph"
    lines: tuple[str, ...]

    @property
    def text(self) -> str:
        return "\n".join(self.lines)

    @property
    def flat(self) -> str:
        """El bloque en una línea: el ajuste de línea del Markdown no es contenido."""
        return " ".join(line.strip() for line in self.lines)


@dataclass(frozen=True)
class _Unit:
    title: str
    blocks: tuple[_Block, ...]


def split_title(markdown: str) -> tuple[str, list[str]]:
    """Separa el título `#` (primera línea no vacía) del resto de líneas."""
    lines = markdown.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    while lines and not lines[0].strip():
        lines.pop(0)
    if not lines:
        raise ChunkingError("documento vacío")
    match = _HEADING.match(lines[0].strip())
    if match is None:
        raise ChunkingError("la primera línea no vacía no es un título '#'")
    return match.group("title").strip(), lines[1:]


def split_blocks(lines: list[str]) -> list[_Block]:
    """Agrupa las líneas en bloques (separados por líneas en blanco) y los clasifica."""
    blocks: list[_Block] = []
    current: list[str] = []
    for line in [*lines, ""]:
        if line.strip():
            current.append(line.rstrip())
        elif current:
            blocks.append(_Block(classify(current), tuple(current)))
            current = []
    return blocks


def classify(lines: list[str]) -> str:
    """Tipo de un bloque según su primera línea y la forma de las demás."""
    first = lines[0].strip()
    if _NUMBERED_ITEM.match(first):
        return "item"
    if first[0] in _QUOTES:
        return "quote"
    if _BULLET.match(first):
        return "list"
    if first.endswith(":") and len(lines) == 1:
        return "lead"
    return "paragraph"


def starts_with_demonstrative(block: _Block) -> bool:
    """`True` si el párrafo retoma lo anterior («Estos tiempos…»)."""
    first_word = block.flat.split(" ", 1)[0].lower()
    return block.kind == "paragraph" and first_word in _DEMONSTRATIVES


def leading_words(text: str) -> str:
    """Primeras palabras literales, hasta el primer signo de cláusula y cortadas en una palabra."""
    match = _CLAUSE_END.search(text)
    clause = (text[: match.start()] if match else text).strip()
    if len(clause) <= MAX_TITLE_LENGTH:
        return clause
    return clause[:MAX_TITLE_LENGTH].rsplit(" ", 1)[0] + "…"


def title_of(block: _Block) -> str:
    """Título literal de un bloque que abre una unidad."""
    text = block.flat
    if block.kind == "item":
        body = _NUMBERED_ITEM.match(text).group("body")
        return body.split(":", 1)[0].strip() if ":" in body else leading_words(body)
    if block.kind == "lead":
        return block.lines[0].strip()[:-1].strip()
    if block.kind == "quote":
        quoted = block.lines[0].strip().strip(_QUOTES).strip()
        return quoted[:-1] if quoted.endswith(".") else quoted
    return leading_words(text)


def group_units(blocks: list[_Block]) -> list[_Unit]:
    """Aplica las reglas de unión del docstring del módulo y devuelve las unidades en orden."""
    units: list[_Unit] = []
    index = 0
    while index < len(blocks):
        block = blocks[index]
        following = blocks[index + 1] if index + 1 < len(blocks) else None

        if block.kind == "lead" and following is not None and following.kind == "list":
            units.append(_Unit(title_of(block), (block, following)))
            index += 2
            continue

        if block.kind == "item" or (block.kind == "lead" and following is not None and following.kind == "item"):
            lead = (block,) if block.kind == "lead" else ()
            start = index + len(lead)
            end = start
            while end < len(blocks) and blocks[end].kind == "item":
                end += 1
            closing = (blocks[end],) if end < len(blocks) and blocks[end].kind == "paragraph" else ()
            for item in blocks[start:end]:
                units.append(_Unit(title_of(item), (*lead, item, *closing)))
            index = end + len(closing)
            continue

        if starts_with_demonstrative(block) and units:
            previous = units.pop()
            units.append(_Unit(previous.title, (*previous.blocks, block)))
            index += 1
            continue

        units.append(_Unit(title_of(block), (block,)))
        index += 1
    return units


def chunk_markdown(markdown: str) -> list[Chunk]:
    """Parte un documento en chunks semánticos. Determinista: mismo texto, mismos chunks."""
    document_title, lines = split_title(markdown)
    units = group_units(split_blocks(lines))
    if not units:
        raise ChunkingError("el documento solo tiene el título")
    return [
        Chunk(
            chunk_index=position,
            section=f"{document_title}{SECTION_SEPARATOR}{unit.title}",
            text="\n\n".join(block.text for block in unit.blocks),
        )
        for position, unit in enumerate(units)
    ]
