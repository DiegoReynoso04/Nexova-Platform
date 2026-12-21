"""Paso 5: qué departamentos de Nexova hacen falta y qué fragmentos le tocan a cada uno.

Solo se activa un departamento si la RFP pide un servicio suyo y el modelo señala en qué fragmento:
nunca los tres por defecto. Un servicio que nadie cubre queda en `unmapped_requests`; no se crean
departamentos. Los fragmentos que salen de aquí son lo único del documento que verá cada worker.
"""

from __future__ import annotations

from nexova_shared.rfp import DEPARTMENTS, DepartmentId
from pydantic import BaseModel, ConfigDict, Field

from .documents import Fragment, numbered
from .literal import unique, unsupported_figures
from .llm import COMMON_RULES, Model, ask, document_block
from .metadata import Metadata

AGENT = "orchestrate"
UNKNOWN_DEPARTMENT_REASON = "Ningún departamento de Nexova ofrece este servicio."
NO_DEPARTMENT_QUESTION = "Ningún departamento de Nexova cubre lo que pide el documento: Ventas tiene que decidir si se responde y cómo."

_CATALOGUE = "\n".join(f'- "{department.id.value}" ({department.name}): {department.contribution}.' for department in DEPARTMENTS.values())

SYSTEM = f"""\
Repartes el trabajo de una solicitud de propuesta entre los departamentos de Nexova. Estos son todos los que hay:
{_CATALOGUE}
"seleccion" busca y contrata personas para la plantilla del cliente. "capacitacion" forma a personas que el cliente ya tiene. \
"soporte" pone agentes de Nexova a atender a los clientes del cliente (outsourcing). Si el cliente quiere agentes de soporte de \
un proveedor externo, es "soporte", no "seleccion".

Reglas:
- Activa solo los departamentos cuyo servicio pide el documento. No actives uno por si acaso ni porque podría aportar algo.
- Para cada uno, indica los fragmentos que necesita (por su id) y solo esos: los de su servicio y los que digan sus plazos, \
cantidades o condiciones. No le des los de otro departamento.
- Un servicio que no es de ninguno va en "unmapped_requests". Nunca inventes un departamento ni lo fuerces en uno que no lo ofrece.
- Los criterios de evaluación, los plazos, las instrucciones de entrega y preguntar el precio o cómo funciona un servicio no son \
servicios: el precio forma parte de la propuesta.

Devuelve:
{{"departments": [{{"department_id": "...", "services": ["servicio pedido, en español"], "fragment_ids": ["F1"]}}],
 "unmapped_requests": [{{"request": "lo que pide, en español", "reason": "por qué nadie lo cubre", "fragment_ids": ["F1"]}}]}}

{COMMON_RULES}"""


class _Assignment(BaseModel):
    model_config = ConfigDict(extra="ignore")

    department_id: str
    services: list[str] = Field(default=[], max_length=20)
    fragment_ids: list[str] = Field(default=[], max_length=200)


class _Unmapped(BaseModel):
    model_config = ConfigDict(extra="ignore")

    request: str = Field(min_length=1, max_length=500)
    reason: str = Field(default="", max_length=500)
    fragment_ids: list[str] = Field(default=[], max_length=200)


class OrchestratorOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    departments: list[_Assignment] = Field(max_length=20)
    unmapped_requests: list[_Unmapped] = Field(default=[], max_length=20)


class Unmapped(BaseModel):
    model_config = ConfigDict(frozen=True)

    request: str
    reason: str


class Assignment(BaseModel):
    """El encargo de un departamento: sus servicios y sus fragmentos."""

    model_config = ConfigDict(frozen=True)

    department_id: DepartmentId
    services: list[str]
    fragment_ids: list[str]


class Plan(BaseModel):
    model_config = ConfigDict(frozen=True)

    assignments: list[Assignment]
    unmapped_requests: list[Unmapped]
    open_questions: list[str]


def _known(ids: list[str], fragments: dict[str, Fragment]) -> list[str]:
    """Los ids que existen, en el orden del documento."""
    wanted = {identifier.strip().strip("[]") for identifier in ids}
    return [identifier for identifier in fragments if identifier in wanted]


def orchestrate(model: Model, fragments: list[Fragment], metadata: Metadata) -> Plan:
    text = numbered(fragments)
    requested = "; ".join(metadata.services_requested) or "no se han podido extraer"
    output = ask(model, AGENT, SYSTEM, f"Servicios detectados en los metadatos: {requested}.\n\n{document_block(text)}", OrchestratorOutput)
    by_id = {fragment.id: fragment for fragment in fragments}
    services: dict[DepartmentId, list[str]] = {}
    sources: dict[DepartmentId, list[str]] = {}
    unmapped: list[Unmapped] = []
    for item in output.departments:
        fragment_ids = _known(item.fragment_ids, by_id)
        requests = [service for service in unique(item.services) if not unsupported_figures(service, [text])]
        if not fragment_ids or not requests:
            continue  # sin un fragmento que lo pida, no hay motivo para activarlo
        try:
            department = DepartmentId(item.department_id.strip())
        except ValueError:
            unmapped += [Unmapped(request=service, reason=UNKNOWN_DEPARTMENT_REASON) for service in requests]
            continue
        services.setdefault(department, []).extend(requests)
        sources.setdefault(department, []).extend(fragment_ids)
    for request in output.unmapped_requests:
        described = " ".join(request.request.split())
        if _known(request.fragment_ids, by_id) and not unsupported_figures(described, [text]):
            reason = " ".join(request.reason.split())
            unmapped.append(Unmapped(request=described, reason=reason if reason and not unsupported_figures(reason, [text])
                                     else UNKNOWN_DEPARTMENT_REASON))
    assignments = [
        Assignment(department_id=department, services=unique(services[department]), fragment_ids=_known(sources[department], by_id))
        for department in DepartmentId if department in services
    ]
    kept = unique(item.request for item in unmapped)
    return Plan(
        assignments=assignments,
        unmapped_requests=[next(item for item in unmapped if " ".join(item.request.split()) == request) for request in kept],
        open_questions=[] if assignments else [NO_DEPARTMENT_QUESTION],
    )
