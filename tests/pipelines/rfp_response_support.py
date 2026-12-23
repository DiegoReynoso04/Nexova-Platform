"""Apoyo de los tests de la respuesta a RFPs: un handoff y borradores inventados para ellos.

El cliente, las cifras y los textos son ficticios; las reglas son las del BRIEFING del Hito 9 §5.
"""

from uuid import UUID

from app.modules.rfp.handoff import DepartmentAnalysis, HandoffMetadata, HandoffPayload, KeyAspect
from app.modules.rfp.models import RFP_TABLES, RfpDepartmentSection, RfpSectionIteration, RfpTicket
from nexova_shared.rfp import DEPARTMENTS, ClientHq, DepartmentId, currency_for
from rfp_response.section import SectionOrder, section_orders
from sqlalchemy import NullPool, create_engine, event
from sqlmodel import Session, select

TICKET = UUID("0a6b4f5e-3c1d-4f55-9a53-6f0d9b1c7e10")
CLIENT = "Almendra Logística S.L."
SELECCION, CAPACITACION, SOPORTE = DepartmentId.SELECCION, DepartmentId.CAPACITACION, DepartmentId.SOPORTE

ASPECTS = {
    SELECCION: [("roles", "Roles a cubrir", "7 jefes de almacén"), ("tiempo_de_cierre", "Tiempo de cierre", "Primeros candidatos en 4 semanas")],
    CAPACITACION: [("participantes", "Participantes", "64 operarios"), ("programas", "Programas de formación", "Prevención de riesgos")],
    SOPORTE: [("agentes", "Dotación de agentes", "9 agentes"), ("turnos", "Turnos", "Tardes y fines de semana")],
}
QUESTIONS = {
    SELECCION: ["¿Cuántas horas de consultoría se requieren?"],
    CAPACITACION: ["¿La formación debe ser presencial, en línea o mixta?"],
    SOPORTE: ["¿Qué canales hay que atender?"],
}

# Un borrador correcto por departamento, en EUR. Entre 100 y 200 palabras, sin cifras de más.
GOOD_BODY = {
    SELECCION: """\
Nexova se encargará de buscar y seleccionar a los 7 jefes de almacén que necesita Almendra Logística. Un consultor hablará con \
vuestro equipo para conocer el puesto, el turno y el tipo de persona que encaja. Después buscará perfiles de forma directa, los \
entrevistará y comprobará sus referencias.

Los primeros candidatos llegarán en 4 semanas, como pedís. El cierre de cada puesto dependerá del perfil y nunca será inferior a \
15 días hábiles. Os contaremos cómo avanza la búsqueda en cada fase, para que podáis decidir con calma.

El precio se cotiza en EUR y se cerrará con vosotros cuando el alcance esté confirmado. La propuesta incluye la garantía de \
satisfacción de Nexova de 90 días. Si algo no funciona en ese plazo, lo revisaremos juntos y buscaremos una solución.""",
    CAPACITACION: """\
Nexova preparará un programa de prevención de riesgos para los 64 operarios de Almendra Logística. Antes de empezar, hablaremos \
con vuestro equipo para conocer el trabajo diario y los riesgos que más os preocupan. Con esa información adaptaremos los \
contenidos y los ejemplos a cada puesto.

Las sesiones serán prácticas y con casos reales del almacén. Al terminar, cada persona recibirá un certificado y vosotros, un \
resumen con lo aprendido y las mejoras que proponemos. La forma de impartir el programa se decidirá con vosotros.

El precio se cotiza en EUR y se cerrará cuando el alcance esté confirmado. La propuesta incluye la garantía de satisfacción de \
Nexova de 90 días. Si el programa no cumple lo acordado en ese plazo, lo revisaremos y lo ajustaremos con vosotros.""",
    SOPORTE: """\
Nexova pondrá en marcha un equipo de 9 agentes para atender a los clientes de Almendra Logística. El equipo cubrirá las tardes y \
fines de semana, que es cuando más consultas recibís. Nosotros elegimos a los agentes, los formamos en vuestro servicio y los \
acompañamos con una persona que supervisa la calidad.

Trabajamos con un SLA de respuesta de 24 horas. Cada mes recibiréis un informe con el servicio prestado, los temas que más se \
repiten y las mejoras que proponemos. Así sabréis en todo momento cómo están vuestros clientes.

El precio se cotiza en EUR y se cerrará con vosotros cuando el alcance esté confirmado. La propuesta incluye la garantía de \
satisfacción de Nexova de 90 días. Si algo no funciona en ese plazo, lo revisaremos juntos.""",
}


def handoff(*departments: DepartmentId, client_hq: ClientHq | None = ClientHq.SPAIN, budget: str | None = None) -> HandoffPayload:
    return HandoffPayload(
        ticket_id=TICKET,
        rfp_id="ALM-77/B",
        metadata=HandoffMetadata(client_name=CLIENT, client_hq=client_hq, currency=currency_for(client_hq), services_requested=[], scope=[],
                                 deadline="14 de octubre de 2031", budget_range=budget, departments_needed=list(departments)),
        departments=[DepartmentAnalysis(
            department_id=item, name=DEPARTMENTS[item].name, owner=DEPARTMENTS[item].owner,
            key_aspects=[KeyAspect(aspect=key, label=label, value=value, source_ids=["F1"]) for key, label, value in ASPECTS[item]],
            open_questions=QUESTIONS[item], source_excerpts=[]) for item in departments],
        overview="Resumen.", workstreams=[], open_questions=["¿Con qué presupuesto cuenta el cliente?"], conflicts=[], unmapped_requests=[],
    )


def order_for(department: DepartmentId, **changes: object) -> SectionOrder:
    return section_orders(handoff(department, **changes))[0]  # type: ignore[arg-type]


def covered(*quotes: str) -> dict:
    """La respuesta del evaluador de pertinencia que da por cubiertos los aspectos, con estas citas."""
    return {"aspects": [{"id": f"A{number}", "covered": bool(quote), "quote": quote} for number, quote in enumerate(quotes, 1)]}


GOOD_QUOTES = {
    SELECCION: covered("buscar y seleccionar a los 7 jefes de almacén", "Los primeros candidatos llegarán en 4 semanas"),
    CAPACITACION: covered("para los 64 operarios de Almendra Logística", "un programa de prevención de riesgos"),
    SOPORTE: covered("un equipo de 9 agentes", "cubrirá las tardes y fines de semana"),
}

# --- Base de datos y modelo de las corridas completas ---------------------------------------------------


def draft(department: DepartmentId, body: str | None = None, **more: object) -> dict:
    """La respuesta de un generador."""
    return {"body": body or GOOD_BODY[department], "open_questions": [], "used_sources": [], **more}


def good_answers(*departments: DepartmentId) -> dict:
    """Un modelo con el que cada sección pasa a la primera."""
    answers: dict = {}
    for item in departments:
        answers[f"generate_{item.value}"] = draft(item)
        answers[f"relevance_{item.value}"] = GOOD_QUOTES[item]
    return answers


def file_engine(path):
    """SQLite en un archivo: las secciones escriben desde varios hilos, cada uno con su conexión.

    `BEGIN IMMEDIATE` hace de `SELECT ... FOR UPDATE`, que SQLite no tiene: una transacción espera a la otra.
    """
    engine = create_engine(f"sqlite:///{path}", poolclass=NullPool, connect_args={"timeout": 20})

    @event.listens_for(engine, "connect")
    def _manual(connection, _record):
        connection.isolation_level = None
        connection.execute("PRAGMA foreign_keys=ON")

    @event.listens_for(engine, "begin")
    def _immediate(connection):
        connection.exec_driver_sql("BEGIN IMMEDIATE")

    for table in RFP_TABLES:
        table.create(engine)
    return engine


def add_ticket(engine, payload: HandoffPayload, **fields: object) -> UUID:
    """Un ticket tal como lo deja la Parte 1: análisis completo y en cola para la respuesta."""
    values = {"status": "analisis_completo", "handoff_status": "pending", "pipeline_state": "queued", "pipeline_attempts": 1} | fields
    with Session(engine) as session:
        ticket = RfpTicket(ticket_id=payload.ticket_id, original_filename="rfp.pdf", raw_pdf_path="x", rfp_id=payload.rfp_id,
                           handoff_payload=payload.model_dump(mode="json"), **values)
        session.add(ticket)
        session.flush()
        ticket.pipeline_state = values["pipeline_state"]  # al insertar, un `None` se cambia por el valor por defecto (`queued`)
        for item in payload.departments:
            row = item.model_dump(mode="json")
            session.add(RfpDepartmentSection(ticket_id=payload.ticket_id, department_id=item.department_id, key_aspects=row["key_aspects"],
                                             open_questions=row["open_questions"], source_excerpts=[]))
        session.commit()
    return payload.ticket_id


def read_ticket(engine, ticket_id: UUID = TICKET) -> RfpTicket:
    with Session(engine) as session:
        ticket = session.get(RfpTicket, ticket_id)
        session.expunge_all()
        return ticket


def read_section(engine, department: DepartmentId) -> RfpDepartmentSection:
    with Session(engine) as session:
        section = session.get(RfpDepartmentSection, (TICKET, department.value))
        session.expunge_all()
        return section


def read_iterations(engine, department: DepartmentId) -> list[RfpSectionIteration]:
    with Session(engine) as session:
        rows = session.exec(select(RfpSectionIteration).where(RfpSectionIteration.department_id == department)
                            .order_by(RfpSectionIteration.iteration)).all()
        session.expunge_all()
        return list(rows)
