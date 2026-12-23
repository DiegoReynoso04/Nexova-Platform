"""Tickets de RFP (SPECS Partes M y N). Bearer, cualquier rol (lo pone `main.py`).

`POST` valida el PDF, lo guarda, crea el ticket y lo encola: 202 sin esperar al análisis,
que corre en el worker (`services/task_queue`). La respuesta (borradores y evaluación) la lanza el
propio análisis al terminar: no tiene ruta. `GET` solo lee.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Query, Request, Response, UploadFile
from sqlmodel import Session

from app.auth.dependencies import get_current_user
from app.auth.models import UserInDB
from app.modules.inventory.database import get_db
from app.modules.tasks.dependencies import task_queue_client

from .schemas import RfpSectionIterationRead, RfpTicketAccepted, RfpTicketDetail, RfpTicketSummary
from .service import create_ticket, get_ticket, list_iterations, list_tickets, receive_pdf

router = APIRouter(prefix="/rfp", tags=["rfp"])

# El estado cambia mientras el worker trabaja y los datos son de clientes: nunca en una caché.
NO_STORE = "no-store"
DEFAULT_LIMIT = 50
MAX_LIMIT = 200

SessionDep = Annotated[Session, Depends(get_db)]


@router.post(
    "/tickets",
    status_code=202,
    response_model=RfpTicketAccepted,
    responses={
        202: {"description": "Ticket creado en `analizando` y encolado. Su detalle, en `Location`."},
        400: {"description": "El contenido no es un PDF (`invalid_pdf`)."},
        413: {"description": "El cuerpo supera MAX_UPLOAD_BYTES (`file_too_large`)."},
        415: {"description": "La extensión o el tipo no son de un PDF (`unsupported_file_type`)."},
        503: {"description": "La base o la cola no responden. No queda ningún ticket a medias."},
    },
)
def upload_rfp(
    request: Request,
    response: Response,
    file: Annotated[UploadFile, File(description="RFP en PDF")],
    user: Annotated[UserInDB, Depends(get_current_user)],
    session: SessionDep,
) -> RfpTicketAccepted:
    pdf = receive_pdf(file.filename, file.content_type, file.file)
    directory = request.app.state.settings.rfp_upload_dir
    accepted = create_ticket(session, task_queue_client(request), directory, pdf, owner_id=str(user.id))
    response.headers["Location"] = request.app.url_path_for("read_rfp_ticket", ticket_id=str(accepted.ticket_id))
    response.headers["Cache-Control"] = NO_STORE
    return accepted


@router.get("/tickets", response_model=list[RfpTicketSummary])
def list_rfp_tickets(
    response: Response, session: SessionDep, limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT
) -> list[RfpTicketSummary]:
    response.headers["Cache-Control"] = NO_STORE
    return list_tickets(session, limit)


@router.get(
    "/tickets/{ticket_id}",
    response_model=RfpTicketDetail,
    responses={404: {"description": "No existe (`rfp_ticket_not_found`)."}},
)
def read_rfp_ticket(ticket_id: UUID, response: Response, session: SessionDep) -> RfpTicketDetail:
    response.headers["Cache-Control"] = NO_STORE
    return get_ticket(session, ticket_id)


@router.get(
    "/tickets/{ticket_id}/iterations",
    response_model=list[RfpSectionIterationRead],
    responses={404: {"description": "No existe (`rfp_ticket_not_found`)."}},
)
def list_rfp_ticket_iterations(ticket_id: UUID, response: Response, session: SessionDep) -> list[RfpSectionIterationRead]:
    response.headers["Cache-Control"] = NO_STORE
    return list_iterations(session, ticket_id)
