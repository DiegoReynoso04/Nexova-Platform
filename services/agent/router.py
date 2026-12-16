"""El enrutador del agente (Hito 8, Parte 2; decisión G): qué fuentes necesita una pregunta.

Decide el modelo, no unas palabras clave: `GENERATION_MODEL` con el cliente de `knowledge_index`
(el mismo que usa el RAG), `temperature=0` y un límite duro de `ROUTER_TIMEOUT_SECONDS`, devuelve un
objeto JSON con las fuentes y los argumentos de cada tool. Después, una validación determinista que
el modelo no puede saltarse:

1. El JSON tiene la forma de `RouterOutput` (Pydantic). Si no, o si el modelo falla o agota el
   tiempo, la ruta es `knowledge` (el comportamiento de la Parte 1) y `fallback_reason` dice por qué.
2. Fuentes: solo `knowledge`, `incidents` e `inventory`, sin repetir; como mucho una tool por
   corrida (la primera que nombra el modelo) y siempre antes que `knowledge`.
3. Un `incident_id` o `id_prefix` que no aparece literalmente en la pregunta, o que no es un UUID o
   un prefijo hexadecimal de al menos 8 caracteres, se descarta. Si el modelo propuso una
   referencia y se descartó, la consulta es `None`: la tool responde `no_reference` y nunca lista
   otras incidencias en su lugar.
4. Un filtro con un valor fuera del vocabulario de `nexova_shared.incidents` se descarta.
5. Con una referencia válida, los filtros no se usan: la incidencia es la que es, tenga el estado que
   tenga.
6. Un `product_id` que no aparece como número en la pregunta se descarta.

El trace guarda la decisión validada (`RouteDecision`) y lo descartado; nunca el texto del modelo.
`knowledge_index` se importa dentro de `llm_route_model`: compilar el grafo no lee su configuración.
"""

import json
import re
from collections.abc import Callable
from uuid import UUID

from nexova_shared.incidents import Branch, IncidentCategory, IncidentOrigin, IncidentStatus
from pydantic import BaseModel, ConfigDict, ValidationError

from agent.state import QUESTION_MAX_LENGTH, SOURCES, RouteDecision, Source
from agent.tools import (
    ID_PREFIX_MIN_LENGTH,
    IncidentQuery,
    InventoryQuery,
    ToolTimeoutError,
    bounded_limit,
    call_with_timeout,
)

# Límite de la llamada al enrutador (segundos): corto, porque la respuesta es un JSON pequeño.
ROUTER_TIMEOUT_SECONDS = 5
ROUTER_TEMPERATURE = 0
ROUTER_MAX_TOKENS = 300
# Longitud máxima de un texto de producto o de una propuesta descartada que se guarda en el trace.
TEXT_MAX_LENGTH = 100

# Pregunta → texto del modelo. La de producción es `llm_route_model`; los tests pasan un doble.
RouteModel = Callable[[str], str]

FILTER_VOCABULARIES: dict[str, tuple[str, ...]] = {
    "status": tuple(member.value for member in IncidentStatus),
    "category": tuple(member.value for member in IncidentCategory),
    "origin": tuple(member.value for member in IncidentOrigin),
    "branch": tuple(member.value for member in Branch),
}
_PREFIX = re.compile(rf"[0-9a-f]{{{ID_PREFIX_MIN_LENGTH}}}[0-9a-f-]{{0,28}}")


def _vocabulary_lines() -> str:
    return "\n".join(f"   - {name}: {', '.join(values)}" for name, values in FILTER_VOCABULARIES.items())


SYSTEM_PROMPT = f"""\
Eres el enrutador del agente de soporte de Nexova. No respondes la pregunta: decides qué fuentes hacen \
falta para responderla y con qué argumentos.

Fuentes:
- "knowledge": la base de conocimiento comercial de Nexova (líneas de servicio, tarifas, plazos y SLA, \
garantías, manejo de objeciones de prospectos). Conocimiento estable.
- "incidents": el gestor de incidencias en vivo: estado, categoría, origen, sucursal y fechas de una \
incidencia (o ticket) concreta, o de las incidencias que cumplen unos filtros.
- "inventory": el inventario en vivo del material de Nexova: el stock actual de un producto.

Reglas:
1. Devuelve solo un objeto JSON, sin texto alrededor ni bloques de código, con esta forma:
   {{"sources": [...], "incidents": {{...}} o null, "inventory": {{...}} o null, "knowledge_question": "..." o null}}
2. "sources" lista las fuentes necesarias en el orden de uso: como mucho una de "incidents" o \
"inventory", siempre antes que "knowledge". Si la pregunta no trata de incidencias ni de stock, \
["knowledge"].
3. "incidents": {{"incident_id": ..., "id_prefix": ..., "status": ..., "category": ..., "origin": ..., \
"branch": ..., "limit": ...}}. Si la pregunta menciona el identificador de una incidencia o de un \
ticket, cópialo literalmente en "incident_id" si está completo o en "id_prefix" si es una parte, \
aunque no parezca un UUID. Nunca inventes un identificador. Los filtros solo admiten estos valores:
{_vocabulary_lines()}
4. "inventory": {{"product_id": ..., "product": ..., "limit": ...}}. "product" es el nombre o el SKU del \
producto como aparece en la pregunta, en singular.
5. "knowledge_question": solo si "sources" tiene una tool y "knowledge": la parte de la pregunta que \
debe responder la base de conocimiento, como una pregunta completa en español. En otro caso, null.
6. Usa null para todo argumento que la pregunta no dé.

Ejemplos:
- «¿Cuánto cuesta un headhunting?» → {{"sources": ["knowledge"], "incidents": null, "inventory": null, \
"knowledge_question": null}}
- «¿Cómo va el ticket 0a1b2c3d?» → {{"sources": ["incidents"], "incidents": {{"incident_id": null, \
"id_prefix": "0a1b2c3d", "status": null, "category": null, "origin": null, "branch": null, "limit": null}}, \
"inventory": null, "knowledge_question": null}}
- «¿Qué incidencias siguen abiertas?» → {{"sources": ["incidents"], "incidents": {{"incident_id": null, \
"id_prefix": null, "status": "open", "category": null, "origin": null, "branch": null, "limit": null}}, \
"inventory": null, "knowledge_question": null}}
- «¿Queda stock de teclados?» → {{"sources": ["inventory"], "incidents": null, "inventory": \
{{"product_id": null, "product": "teclado", "limit": null}}, "knowledge_question": null}}
- «¿En qué estado está la incidencia 0a1b2c3d y cuánto dura una búsqueda?» → {{"sources": ["incidents", \
"knowledge"], "incidents": {{"incident_id": null, "id_prefix": "0a1b2c3d", "status": null, "category": null, \
"origin": null, "branch": null, "limit": null}}, "inventory": null, "knowledge_question": "¿Cuánto dura una \
búsqueda?"}}
"""


# --- Esquema de la respuesta del modelo -------------------------------------------------------


class IncidentArguments(BaseModel):
    model_config = ConfigDict(extra="ignore")

    incident_id: str | None = None
    id_prefix: str | None = None
    status: str | None = None
    category: str | None = None
    origin: str | None = None
    branch: str | None = None
    limit: int | None = None


class InventoryArguments(BaseModel):
    model_config = ConfigDict(extra="ignore")

    product_id: int | None = None
    product: str | None = None
    limit: int | None = None


class RouterOutput(BaseModel):
    """La forma que debe tener el JSON del modelo. Las claves de más se ignoran."""

    model_config = ConfigDict(extra="ignore")

    sources: list[str]
    incidents: IncidentArguments | None = None
    inventory: InventoryArguments | None = None
    knowledge_question: str | None = None


# --- El modelo -----------------------------------------------------------------------------------


def llm_route_model(question: str) -> str:
    """El texto que devuelve `GENERATION_MODEL` para `question`, con el cliente de `knowledge_index`."""
    import knowledge_index as ki  # noqa: PLC0415 (diferida: compilar no debe requerir la configuración del LLM)

    settings = ki.llm_settings()
    response = ki.llm_client(settings).chat.completions.create(
        model=settings.generation_model,
        messages=[{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": question}],
        temperature=ROUTER_TEMPERATURE,
        max_tokens=ROUTER_MAX_TOKENS,
        timeout=ki.llm_timeout(ROUTER_TIMEOUT_SECONDS),
    )
    choice = response.choices[0] if response.choices else None
    return (choice.message.content or "") if choice is not None else ""


# --- La decisión ---------------------------------------------------------------------------------


def knowledge_route(reason: str | None = None, discarded: list[str] | None = None) -> RouteDecision:
    """La ruta de la Parte 1. Con `reason`, es un fallback del enrutador."""
    return RouteDecision(sources=["knowledge"], incident_query=None, inventory_query=None, knowledge_question=None,
                         fallback=reason is not None, fallback_reason=reason, discarded=list(discarded or []))


def _clip(value: object) -> str:
    return str(value)[:TEXT_MAX_LENGTH]


def parse_output(raw: str) -> RouterOutput:
    """El objeto JSON del texto del modelo (admite un bloque ```json alrededor). `ValueError` si no lo hay."""
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end < start:
        raise ValueError("no hay un objeto JSON")
    return RouterOutput.model_validate(json.loads(raw[start:end + 1]))


def _canonical_uuid(value: str) -> str | None:
    """El UUID completo en su forma con guiones, también si la pregunta lo trae sin ellos. Si no lo es, `None`."""
    try:
        canonical = str(UUID(value))
    except ValueError:
        return None
    return canonical if value in (canonical, canonical.replace("-", "")) else None


def _incident_query(arguments: IncidentArguments, question: str, discarded: list[str]) -> IncidentQuery | None:
    text = question.lower()
    incident_id: str | None = None
    id_prefix: str | None = None
    proposed = [value.strip().lower() for value in (arguments.incident_id, arguments.id_prefix) if value and value.strip()]
    for value in proposed:
        if value not in text:
            discarded.append(f"referencia que no está en la pregunta: {_clip(value)}")
        elif (canonical := _canonical_uuid(value)) is not None:
            incident_id = incident_id or canonical
        elif _PREFIX.fullmatch(value):
            id_prefix = id_prefix or value
        else:
            discarded.append(f"referencia que no es un UUID ni un prefijo de {ID_PREFIX_MIN_LENGTH} hexadecimales: {_clip(value)}")
    if proposed and incident_id is None and id_prefix is None:
        return None
    filters: dict[str, str | None] = {}
    for name, vocabulary in FILTER_VOCABULARIES.items():
        value = getattr(arguments, name)
        value = value.strip().lower() if isinstance(value, str) and value.strip() else None
        if value is not None and value not in vocabulary:
            discarded.append(f"{name} fuera del vocabulario: {_clip(value)}")
            value = None
        filters[name] = value
    if proposed:
        # La pregunta señala una incidencia: filtrar además por el estado por el que se pregunta («¿está
        # resuelta la 91fa0c77?») diría «no la encuentro» de una incidencia que existe.
        filters = dict.fromkeys(filters)
    return IncidentQuery(incident_id=incident_id, id_prefix=None if incident_id else id_prefix, status=filters["status"],
                         category=filters["category"], origin=filters["origin"], branch=filters["branch"],
                         limit=bounded_limit(arguments.limit))


def _inventory_query(arguments: InventoryArguments, question: str, discarded: list[str]) -> InventoryQuery | None:
    product_id = arguments.product_id
    if product_id is not None and not re.search(rf"(?<!\d){product_id}(?!\d)", question):
        discarded.append(f"product_id que no está en la pregunta: {product_id}")
        product_id = None
    product = (arguments.product or "").strip()[:TEXT_MAX_LENGTH] or None
    if product_id is None and product is None:
        return None
    return InventoryQuery(product_id=product_id, product=None if product_id is not None else product,
                          limit=bounded_limit(arguments.limit))


def validate(output: RouterOutput, question: str) -> RouteDecision:
    """Las comprobaciones deterministas de la decisión del modelo (docstring del módulo, 2–6)."""
    discarded: list[str] = []
    sources: list[Source] = []
    for name in output.sources:
        if name not in SOURCES:
            discarded.append(f"fuente desconocida: {_clip(name)}")
        elif name in sources:
            continue
        elif name != "knowledge" and any(source != "knowledge" for source in sources):
            discarded.append(f"segunda tool en la misma corrida: {name}")
        else:
            sources.append(name)  # type: ignore[arg-type]
    if not sources:
        return knowledge_route("sin fuentes", discarded)
    sources.sort(key=lambda source: source == "knowledge")  # la tool, antes que el conocimiento

    incident_query = _incident_query(output.incidents or IncidentArguments(), question, discarded) \
        if "incidents" in sources else None
    inventory_query = _inventory_query(output.inventory or InventoryArguments(), question, discarded) \
        if "inventory" in sources else None
    knowledge_question = None
    if "knowledge" in sources and len(sources) > 1 and output.knowledge_question:
        knowledge_question = " ".join(output.knowledge_question.split())[:QUESTION_MAX_LENGTH] or None
    return RouteDecision(sources=sources, incident_query=incident_query, inventory_query=inventory_query,
                         knowledge_question=knowledge_question, fallback=False, fallback_reason=None,
                         discarded=discarded)


def decide(question: str, model: RouteModel, timeout: float = ROUTER_TIMEOUT_SECONDS) -> RouteDecision:
    """La decisión validada para `question`. Nunca lanza: ante cualquier fallo, la ruta de la Parte 1."""
    try:
        raw = call_with_timeout(lambda: model(question), timeout)
    except ToolTimeoutError:
        return knowledge_route("timeout")
    except Exception as error:  # noqa: BLE001 (sin enrutador, la Parte 1: el RAG decide si puede responder)
        return knowledge_route(f"model_error: {type(error).__name__}")
    try:
        output = parse_output(raw)
    except (ValueError, ValidationError) as error:
        reason = "invalid_schema" if isinstance(error, ValidationError) else "invalid_json"
        return knowledge_route(reason)
    return validate(output, question)
