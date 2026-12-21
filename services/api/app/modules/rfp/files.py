"""El PDF subido, en `data/raw/rfp/<ticket_id>.pdf` (ignorado por git).

Aquí solo se comprueba que el archivo es un PDF (extensión, tipo declarado y cabecera
`%PDF-`) y se guarda. No se lee su contenido: eso lo hace el pipeline, en el worker.
"""

import os
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import BinaryIO
from uuid import UUID

from app.core.errors import ApiError, StorageUnavailableError, log_storage_failure

from .models import NAME_MAX_LENGTH

# La ruta que se guarda en la base: relativa a la raíz del repositorio, la misma en el host y en Docker.
RAW_PDF_PREFIX = "data/raw/rfp"
PDF_SUFFIX = ".pdf"
PDF_HEADER = b"%PDF-"
# `application/octet-stream`: lo que declara un cliente que no reconoce la extensión.
PDF_CONTENT_TYPES = frozenset({"application/pdf", "application/x-pdf", "application/octet-stream"})
RFP_FILES_STORE = "rfp_files"


class NotAPdfError(ApiError):
    """La extensión o el tipo declarado no son de un PDF."""

    def __init__(self) -> None:
        super().__init__(415, "unsupported_file_type", "only .pdf files are accepted")


class InvalidPdfError(ApiError):
    """Se llama .pdf, pero su contenido no lo es (o está vacío)."""

    def __init__(self) -> None:
        super().__init__(400, "invalid_pdf", "the file is not a valid PDF")


def clean_filename(filename: str | None) -> str:
    """Solo el nombre, sin carpetas ni caracteres de control, con el tope de la columna."""
    name = PurePosixPath(PureWindowsPath(filename or "").name).name
    printable = "".join(character for character in name if character.isprintable()).strip()
    if len(printable) <= NAME_MAX_LENGTH:
        return printable
    return printable[: NAME_MAX_LENGTH - len(PDF_SUFFIX)] + PDF_SUFFIX


def read_pdf(filename: str, content_type: str | None, stream: BinaryIO) -> bytes:
    """Los bytes del PDF, ya validado. El tamaño lo limita antes `BodySizeLimitMiddleware` (413)."""
    declared = (content_type or "").partition(";")[0].strip().lower()
    if not filename.lower().endswith(PDF_SUFFIX) or (declared and declared not in PDF_CONTENT_TYPES):
        raise NotAPdfError()
    content = stream.read()
    if not content.startswith(PDF_HEADER):
        raise InvalidPdfError()
    return content


def pdf_name(ticket_id: UUID) -> str:
    return f"{ticket_id}{PDF_SUFFIX}"


def save_pdf(directory: Path, ticket_id: UUID, content: bytes) -> Path:
    """Escritura atómica: el worker nunca ve un PDF a medias."""
    target = directory / pdf_name(ticket_id)
    partial = target.with_suffix(".pdf.part")
    try:
        directory.mkdir(parents=True, exist_ok=True)
        partial.write_bytes(content)
        os.replace(partial, target)
    except OSError as error:
        log_storage_failure(RFP_FILES_STORE, error)
        partial.unlink(missing_ok=True)
        raise StorageUnavailableError() from None
    return target


def delete_pdf(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError as error:
        log_storage_failure(RFP_FILES_STORE, error)
