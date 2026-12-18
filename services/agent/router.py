"""El enrutador del agente (Hito 8, Parte 2; decisión G): qué fuentes necesita una pregunta.

Decide el modelo, no unas palabras clave: `GENERATION_MODEL` con el cliente de `knowledge_index`
(el mismo que usa el RAG), `temperature=0` y un límite duro de `ROUTER_TIMEOUT_SECONDS`, devuelve un
objeto JSON con las fuentes y los argumentos de cada tool. Después, una validación determinista que
el modelo no puede saltarse:

1. El JSON tiene la forma de `RouterOutput` (Pydantic) y alguna fuente conocida. Si no, o si el modelo
   falla o agota el tiempo, decide una regla fija (`fallback_route`): con una referencia de incidencia en
   la pregunta, `incidents` con ella; si no, `knowledge` (el comportamiento de la Parte 1). Solo
   entonces: si el modelo responde, su decisión manda.
2. Fuentes: solo `knowledge`, `incidents` e `inventory`, sin repetir; como mucho una tool por
   corrida (la primera que nombra el modelo) y siempre antes que `knowledge`.
3. Un `incident_id` o `id_prefix` que no aparece literalmente en la pregunta, o que no es un UUID o
   un prefijo hexadecimal de al menos 8 caracteres, se descarta. Si el modelo propuso una
   referencia y se descartó, la consulta es `None`: la tool responde `no_reference` y nunca lista
   otras incidencias en su lugar.
4. Un filtro con un valor fuera del vocabulario de `nexova_shared.incidents` se descarta y queda en
   `unsupported_filters`, junto con los criterios que no corresponden a ningún filtro (`unsupported`). Si
   no queda ningún otro criterio, la consulta es `None` y la tool responde `unsupported_filter`: el
   total del gestor no es la respuesta a «¿cuántas hay en Madrid?».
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

from nexova_shared.incidents import BRANCH_LABELS, Branch, IncidentCategory, IncidentOrigin, IncidentStatus
from pydantic import BaseModel, ConfigDict, ValidationError

from agent.state import QUESTION_MAX_LENGTH, SOURCES, RouteDecision, Source
from agent.tools import (
    ID_PREFIX_MIN_LENGTH,
    IncidentQuery,
    InventoryQuery,
    ToolTimeoutError,
    UnsupportedFilter,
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
# Las palabras del nombre para mostrar de cada sucursal (`_branch_value`).
_BRANCH_WORDS = {branch.value: set(re.findall(r"\w+", label.casefold())) for branch, label in BRANCH_LABELS.items()}
_PREFIX_PATTERN = rf"[0-9a-f]{{{ID_PREFIX_MIN_LENGTH}}}[0-9a-f-]{{0,28}}"
_PREFIX = re.compile(_PREFIX_PATTERN)
# El mismo patrón, como palabra suelta dentro de la pregunta (para cuando el modelo no responde).
_REFERENCE_IN_TEXT = re.compile(rf"(?<![\w-]){_PREFIX_PATTERN}(?!\w)")


def _vocabulary_lines() -> str:
    lines = [f"   - {name}: {', '.join(values)}" for name, values in FILTER_VOCABULARIES.items()]
    labels = "; ".join(f"{branch.value} es «{label}»" for branch, label in BRANCH_LABELS.items())
    return "\n".join([*lines, f"   Nombres de las sucursales: {labels}."])


# Corto a propósito: con ejemplos que repetían cada argumento vacío (1 259 tokens), la mediana de la
# llamada pasaba de 2,2 a 4,1 s y parte de las preguntas agotaba el límite.
SYSTEM_PROMPT = f"""\
Eres el enrutador del agente de soporte de Nexova. No respondes la pregunta: decides qué fuentes hacen \
falta para responderla y con qué argumentos.

Fuentes:
- "knowledge": la base de conocimiento comercial de Nexova (líneas de servicio, tarifas, plazos y SLA, \
garantías, manejo de objeciones de prospectos). Conocimiento estable.
- "incidents": el gestor de incidencias en vivo: una incidencia (o ticket) concreta, o las que cumplen \
unos filtros.
- "inventory": el inventario en vivo: el stock actual de un producto.

Reglas:
1. Devuelve solo un objeto JSON en una línea, sin texto alrededor. Omite las claves que la pregunta no dé.
2. "sources": las fuentes necesarias, en orden: como mucho una de "incidents" o "inventory", siempre antes \
que "knowledge". Si la pregunta no trata de incidencias ni de stock, ["knowledge"].
3. "incidents": admite "incident_id", "id_prefix", "status", "category", "origin", "branch", "limit" y \
"unsupported". El identificador de una incidencia o de un ticket se copia literalmente en "incident_id" si \
está completo o en "id_prefix" si es una parte, aunque no parezca un UUID; nunca lo inventes. Valores de los \
filtros:
{_vocabulary_lines()}
   Si la pregunta acota las incidencias con algo que no es ninguno de esos valores, no lo omitas ni lo \
cambies por otro parecido: copia sus palabras. Un lugar que no es una de las sucursales, o que puede ser más \
de una, va en "branch"; lo que no es de ningún filtro (prioridad, fecha, persona), en "unsupported". "Ahora", \
"hoy", "últimas" y "recientes" no acotan nada: los listados ya van de la más reciente a la más antigua.
4. "inventory": admite "product_id", "product" (nombre o SKU, en singular) y "limit".
5. "knowledge_question": solo si hay una tool y "knowledge": la parte que debe responder la base de \
conocimiento, como una pregunta completa en español.

Ejemplos:
- «¿Cuánto cuesta un headhunting?» → {{"sources": ["knowledge"]}}
- «¿Cómo va el ticket 0a1b2c3d?» → {{"sources": ["incidents"], "incidents": {{"id_prefix": "0a1b2c3d"}}}}
- «¿Qué incidencias abiertas hay en Lisboa?» → {{"sources": ["incidents"], "incidents": {{"status": "open", \
"branch": "Lisboa"}}}}
- «Dime las 2 últimas incidencias graves» → {{"sources": ["incidents"], "incidents": {{"limit": 2, \
"unsupported": ["graves"]}}}}
- «¿Queda stock de teclados?» → {{"sources": ["inventory"], "inventory": {{"product": "teclado"}}}}
- «¿En qué estado está la incidencia 0a1b2c3d y cuánto dura una búsqueda?» → {{"sources": ["incidents", \
"knowledge"], "incidents": {{"id_prefix": "0a1b2c3d"}}, "knowledge_question": "¿Cuánto dura una búsqueda?"}}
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
    unsupported: list[str] | str | None = None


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


def fallback_route(question: str, reason: str, discarded: list[str] | None = None) -> RouteDecision:
    """La ruta cuando el modelo no da una decisión utilizable (`reason`), con una regla fija.

    Con una referencia de incidencia en la pregunta (un UUID o un prefijo de 8 hexadecimales o más: el
    mismo patrón que valida la decisión del modelo), `incidents` con la primera; si no, `knowledge`."""
    reference = _REFERENCE_IN_TEXT.search(question.lower())
    query = None
    if reference is not None:
        query = _incident_query(IncidentArguments(id_prefix=reference.group().rstrip("-")), question, [], [])
    return RouteDecision(sources=["knowledge"] if query is None else ["incidents"], incident_query=query,
                         inventory_query=None, knowledge_question=None, unsupported_filters=[], router_fallback=True,
                         fallback_reason=reason, fallback_rule="knowledge" if query is None else "incident_reference",
                         discarded=list(discarded or []))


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


def _branch_value(text: str) -> str:
    """El valor de la sucursal que nombra `text` («Miami Office» o «Miami» → `miami_office`).

    Solo si todas sus palabras están en el nombre de una única sucursal: «Valencia» está en dos, y
    «Madrid» en ninguna; entonces `text` se queda igual y el vocabulario lo descarta."""
    words = set(re.findall(r"\w+", text.casefold()))
    named = [value for value, label in _BRANCH_WORDS.items() if words and words <= label]
    return named[0] if len(named) == 1 else text


def _as_written(value: str, question: str) -> str | None:
    """`value` tal como está escrito en la pregunta, o `None` si no aparece en ella."""
    found = re.search(re.escape(value), question, re.IGNORECASE)
    return found.group()[:TEXT_MAX_LENGTH] if found else None


def _incident_query(arguments: IncidentArguments, question: str, discarded: list[str],
                    unsupported: list[UnsupportedFilter]) -> IncidentQuery | None:
    """Los argumentos validados, o `None` si no queda nada que consultar: se descartó la referencia, o
    todos los criterios están en `unsupported` (que esta función rellena, como `discarded`)."""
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
    not_supported: list[UnsupportedFilter] = []
    for name, vocabulary in FILTER_VOCABULARIES.items():
        value = getattr(arguments, name)
        value = value.strip().lower() if isinstance(value, str) and value.strip() else None
        if name == "branch" and value is not None and value not in vocabulary:
            value = _branch_value(value)
        if value is not None and value not in vocabulary:
            discarded.append(f"{name} fuera del vocabulario: {_clip(value)}")
            not_supported.append(UnsupportedFilter(filter=name, value=_as_written(value, question)))  # type: ignore[typeddict-item]
            value = None
        filters[name] = value
    others = [arguments.unsupported] if isinstance(arguments.unsupported, str) else arguments.unsupported or []
    for other in filter(None, map(str.strip, others)):
        written = _as_written(other, question)
        if any((item["value"] or "").casefold() == (written or "").casefold() for item in not_supported):
            continue  # el mismo criterio, ya dicho (o ya hay uno sin cita)
        discarded.append(f"criterio que el gestor no tiene: {_clip(other)}")
        not_supported.append(UnsupportedFilter(filter="other", value=written))
    if proposed:
        # La pregunta señala una incidencia: filtrar además por el estado por el que se pregunta («¿está
        # resuelta la 91fa0c77?») diría «no la encuentro» de una incidencia que existe.
        filters = dict.fromkeys(filters)
    else:
        unsupported.extend(not_supported)
        if unsupported and not any(filters.values()):
            return None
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
        return fallback_route(question, "sin fuentes", discarded)
    sources.sort(key=lambda source: source == "knowledge")  # la tool, antes que el conocimiento

    unsupported: list[UnsupportedFilter] = []
    incident_query = _incident_query(output.incidents or IncidentArguments(), question, discarded, unsupported) \
        if "incidents" in sources else None
    inventory_query = _inventory_query(output.inventory or InventoryArguments(), question, discarded) \
        if "inventory" in sources else None
    knowledge_question = None
    if "knowledge" in sources and len(sources) > 1 and output.knowledge_question:
        knowledge_question = " ".join(output.knowledge_question.split())[:QUESTION_MAX_LENGTH] or None
    return RouteDecision(sources=sources, incident_query=incident_query, inventory_query=inventory_query,
                         knowledge_question=knowledge_question, unsupported_filters=unsupported,
                         router_fallback=False, fallback_reason=None, fallback_rule=None, discarded=discarded)


def decide(question: str, model: RouteModel, timeout: float = ROUTER_TIMEOUT_SECONDS) -> RouteDecision:
    """La decisión validada para `question`. Nunca lanza: ante cualquier fallo, la regla de `fallback_route`."""
    try:
        raw = call_with_timeout(lambda: model(question), timeout)
    except ToolTimeoutError:
        return fallback_route(question, "timeout")
    except Exception as error:  # noqa: BLE001 (sin enrutador decide una regla fija, nunca un 500)
        return fallback_route(question, f"model_error: {type(error).__name__}")
    try:
        output = parse_output(raw)
    except (ValueError, ValidationError) as error:
        reason = "invalid_schema" if isinstance(error, ValidationError) else "invalid_json"
        return fallback_route(question, reason)
    return validate(output, question)
