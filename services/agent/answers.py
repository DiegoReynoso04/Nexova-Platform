"""Textos de las respuestas de las tools, sin LLM (Hito 8, Parte 2; decisiones E y F).

- `tool_answer`: la salida tipada de una tool convertida en texto con una plantilla determinista.
  El estado, la categoría y el origen salen tal cual los devuelve el gestor (es la convención de
  `nexova_shared.incidents`: solo la sucursal tiene nombre para mostrar, `BRANCH_LABELS`). El
  modelo nunca ve estos datos, así que no puede inventar un estado.
- `fallback_answer`: una respuesta fija y honesta por tool y causa (`timeout`, `unavailable`,
  `not_found`, `no_reference`). Nunca menciona un estado ni un stock.
- `unsupported_filter_answer`: la pregunta solo da criterios que el gestor no tiene («en Madrid»). Dice
  cuáles y qué valores sí existen (los de `nexova_shared.incidents`), sin contar ni listar nada. Si
  otro filtro sí se aplicó, `incidents_answer` empieza por eso mismo, antes del recuento.
- `combine`: une la respuesta de la tool y la del RAG en una sola, con una única línea
  «Fuentes:», sin pasarle nada al modelo.

Cada respuesta termina con «Fuentes: …», como las del RAG: «gestor de incidencias», «inventario»
o «ninguna» cuando no se pudo confirmar nada.
"""

from collections.abc import Sequence
from datetime import UTC, datetime

from nexova_shared.incidents import BRANCH_LABELS, Branch, IncidentCategory, IncidentOrigin, IncidentStatus

from agent.tools import (
    IncidentLookup,
    IncidentQuery,
    IncidentRecord,
    InventoryLookup,
    InventoryQuery,
    StockRecord,
    ToolFailureCause,
    ToolName,
    UnsupportedFilter,
)

SOURCE_LABELS: dict[ToolName, str] = {"incidents": "gestor de incidencias", "inventory": "inventario"}
NO_SOURCES = "Fuentes: ninguna"
SOURCES_HEADER = "Fuentes:"

# Respuestas fijas del fallback: sin estado, sin stock y sin datos inventados.
FALLBACK_ANSWERS: dict[ToolName, dict[ToolFailureCause, str]] = {
    "incidents": {
        "timeout": ("No he podido confirmar el estado de esa incidencia ahora mismo: el gestor de incidencias no ha "
                    "respondido a tiempo. Vuelve a preguntármelo en unos minutos."),
        "unavailable": ("No he podido confirmar el estado de esa incidencia ahora mismo: el gestor de incidencias no "
                        "está disponible. Vuelve a preguntármelo en unos minutos."),
        "not_found": ("No encuentro ninguna incidencia con ese identificador en el gestor de incidencias. Revisa que "
                      "el identificador esté completo y bien escrito."),
        "no_reference": ("No encuentro ninguna incidencia con ese identificador: en el gestor de incidencias cada "
                         "incidencia se identifica con un UUID (o, al menos, sus 8 primeros caracteres), y la pregunta "
                         "no incluye ninguno."),
    },
    "inventory": {
        "timeout": ("No he podido confirmar el stock de ese producto ahora mismo: el inventario no ha respondido a "
                    "tiempo. Vuelve a preguntármelo en unos minutos."),
        "unavailable": ("No he podido confirmar el stock de ese producto ahora mismo: el inventario no está "
                        "disponible. Vuelve a preguntármelo en unos minutos."),
        "not_found": ("No encuentro ningún producto con ese nombre o identificador en el inventario. Revisa el "
                      "nombre o dime su SKU."),
        "no_reference": "No sé de qué producto quieres saber el stock: dime su nombre o su SKU.",
    },
}
# Cómo se nombra cada filtro y qué valores admite, para decir qué no se pudo filtrar:
# (el que falta, «esa sucursal», «Las sucursales son», valores).
_FILTER_TEXTS: dict[str, tuple[str, str, str, tuple[str, ...]]] = {
    "status": ("el estado", "ese estado", "Los estados son", tuple(IncidentStatus)),
    "category": ("la categoría", "esa categoría", "Las categorías son", tuple(IncidentCategory)),
    "origin": ("el origen", "ese origen", "Los orígenes son", tuple(IncidentOrigin)),
    "branch": ("la sucursal", "esa sucursal", "Las sucursales son", tuple(BRANCH_LABELS.values())),
}
_FILTERS_OF_THE_MANAGER = "solo filtra por estado, categoría, origen y sucursal"
# Con `not_found` el servicio sí respondió (y dijo que no existe): es la fuente de la respuesta.
_CONFIRMED_BY_THE_SERVICE: frozenset[ToolFailureCause] = frozenset({"not_found"})


def with_sources(body: str, sources: Sequence[str]) -> str:
    if not sources:
        return f"{body}\n\n{NO_SOURCES}"
    if len(sources) == 1 and not sources[0].startswith("- "):
        return f"{body}\n\n{SOURCES_HEADER} {sources[0]}"
    lines = [source if source.startswith("- ") else f"- {source}" for source in sources]
    return f"{body}\n\n{SOURCES_HEADER}\n" + "\n".join(lines)


def _when(value: str) -> str:
    return datetime.fromisoformat(value).astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")


def _branch(value: str) -> str:
    try:
        return BRANCH_LABELS[Branch(value)]
    except ValueError:
        return value


# --- Incidencias -------------------------------------------------------------------------------


def _incident_detail(record: IncidentRecord) -> str:
    return (
        f"La incidencia {record['id']} («{record['title']}») está en estado «{record['status']}».\n"
        f"- Categoría: {record['category']}\n"
        f"- Origen: {record['origin']}\n"
        f"- Sucursal: {_branch(record['branch'])}\n"
        f"- Creada: {_when(record['created_at'])}\n"
        f"- Última actualización: {_when(record['updated_at'])}"
    )


def _incident_line(record: IncidentRecord) -> str:
    return (f"- {record['id']} («{record['title']}»): estado «{record['status']}», categoría {record['category']}, "
            f"origen {record['origin']}, sucursal {_branch(record['branch'])}, creada {_when(record['created_at'])}, "
            f"actualizada {_when(record['updated_at'])}.")


def _values(values: Sequence[str]) -> str:
    return f"{', '.join(values[:-1])} y {values[-1]}"


def _unsupported_alone(item: UnsupportedFilter) -> str:
    """«El gestor de incidencias no tiene la sucursal «Madrid». Las sucursales son: …»"""
    value = item["value"]
    if item["filter"] == "other":
        criterion = f"«{value}»" if value else "ese criterio"
        return f"El gestor de incidencias no permite filtrar por {criterion}: {_FILTERS_OF_THE_MANAGER}."
    name, that, plural, values = _FILTER_TEXTS[item["filter"]]
    return f"El gestor de incidencias no tiene {f'{name} «{value}»' if value else that}. {plural}: {_values(values)}."


def _unsupported_besides(item: UnsupportedFilter) -> str:
    """«No he podido filtrar por «Madrid»: el gestor de incidencias no tiene esa sucursal. …»"""
    criterion = f"«{item['value']}»" if item["value"] else "uno de los criterios"
    if item["filter"] == "other":
        return f"No he podido filtrar por {criterion}: el gestor de incidencias {_FILTERS_OF_THE_MANAGER}."
    _, that, plural, values = _FILTER_TEXTS[item["filter"]]
    return (f"No he podido filtrar por {criterion}: el gestor de incidencias no tiene {that}. "
            f"{plural}: {_values(values)}.")


def _applied_filters(query: IncidentQuery) -> str:
    """Qué filtros se aplicaron a un listado."""
    applied = [f"{label} «{value}»" for label, value in (
        ("estado", query["status"]), ("categoría", query["category"]), ("origen", query["origin"]),
        ("sucursal", _branch(query["branch"]) if query["branch"] else None)) if value]
    return f"Filtros aplicados: {', '.join(applied) or 'ninguno'}. El gestor {_FILTERS_OF_THE_MANAGER}."


def _criteria(query: IncidentQuery) -> str:
    parts = []
    if query["id_prefix"]:
        parts.append(f"cuyo identificador empieza por «{query['id_prefix']}»")
    if query["status"]:
        parts.append(f"con estado «{query['status']}»")
    if query["category"]:
        parts.append(f"de categoría «{query['category']}»")
    if query["origin"]:
        parts.append(f"de origen «{query['origin']}»")
    if query["branch"]:
        parts.append(f"de la sucursal {_branch(query['branch'])}")
    return (" " + ", ".join(parts)) if parts else ""


def incidents_answer(query: IncidentQuery, output: IncidentLookup, unsupported: Sequence[UnsupportedFilter] = ()) -> str:
    """La respuesta de un registro o de un listado. Con `unsupported`, primero lo que no se pudo filtrar:
    el recuento de los demás criterios no puede ser lo primero que se lea."""
    shown = output["incidents"]
    if output["total"] == 1 and len(shown) == 1:
        body = _incident_detail(shown[0])
    elif output["total"] == 0:
        body = f"No hay ninguna incidencia{_criteria(query)} en el gestor de incidencias ahora mismo."
    else:
        more = f" (muestro las {len(shown)} más recientes)" if output["total"] > len(shown) else ""
        body = f"Hay {output['total']} incidencias{_criteria(query)}{more}:\n" + "\n".join(map(_incident_line, shown))
    if not (query["incident_id"] or query["id_prefix"]):
        body = f"{body}\n\n{_applied_filters(query)}"
    if unsupported:
        body = "\n\n".join([*map(_unsupported_besides, unsupported), f"Con el resto de criterios:\n{body}"])
    return with_sources(body, [SOURCE_LABELS["incidents"]])


# --- Inventario --------------------------------------------------------------------------------


def _stock_phrase(record: StockRecord) -> str:
    units = record["current_stock"]
    if units <= 0:
        return "no queda stock (0 unidades)"
    return "hay 1 unidad en stock" if units == 1 else f"hay {units} unidades en stock"


def _product(record: StockRecord) -> str:
    return f"«{record['name']}» (SKU {record['sku']}, oficina {record['office']})"


def inventory_answer(query: InventoryQuery, output: InventoryLookup) -> str:
    shown = output["products"]
    if len(shown) == 1 and output["total"] == 1:
        body = f"Del producto {_product(shown[0])} {_stock_phrase(shown[0])} ahora mismo."
    else:
        more = f" (muestro {len(shown)})" if output["total"] > len(shown) else ""
        lines = [f"- {_product(record)}: {_stock_phrase(record)}." for record in shown]
        body = f"Hay {output['total']} productos que coinciden{more}:\n" + "\n".join(lines)
    return with_sources(body, [SOURCE_LABELS["inventory"]])


# --- Fallback y unión con el RAG ---------------------------------------------------------------


def fallback_answer(tool: ToolName, cause: ToolFailureCause) -> str:
    sources = [SOURCE_LABELS[tool]] if cause in _CONFIRMED_BY_THE_SERVICE else []
    return with_sources(FALLBACK_ANSWERS[tool][cause], sources)


def unsupported_filter_answer(unsupported: Sequence[UnsupportedFilter]) -> str:
    """Solo había criterios que el gestor no tiene: ni recuento ni listado, y sin consultar nada."""
    return with_sources("\n\n".join(map(_unsupported_alone, unsupported)), [])


def split_sources(answer: str) -> tuple[str, list[str]]:
    """(cuerpo, fuentes) de una respuesta que termina en «Fuentes: …» (de una tool o del RAG).

    «Fuentes: ninguna» → sin fuentes. Si no hay línea «Fuentes:», todo es cuerpo."""
    index = answer.rfind(SOURCES_HEADER)
    if index < 0:
        return answer.strip(), []
    body, tail = answer[:index].rstrip(), answer[index + len(SOURCES_HEADER):].strip()
    if not tail or tail.casefold() == "ninguna":
        return body, []
    lines = [line.strip() for line in tail.splitlines() if line.strip()]
    return body, [line.removeprefix("-").strip() for line in lines]


def combine(tool_answer: str, knowledge_answer: str) -> str:
    """La parte de la tool primero y la del RAG después, con las fuentes de las dos en una sola lista."""
    tool_body, tool_sources = split_sources(tool_answer)
    knowledge_body, knowledge_sources = split_sources(knowledge_answer)
    sources = [f"- {source}" for source in [*tool_sources, *knowledge_sources]]
    return with_sources(f"{tool_body}\n\n{knowledge_body}", sources)
