"""Paso 7: «qué pedir a quién». El modelo redacta; los hechos, los responsables y los conflictos no son suyos.

Recibe solo datos ya validados (ni el documento ni los fragmentos). El responsable lo pone el código
desde el BRIEFING. Si el texto trae una cifra que no está en esos datos, o le falta un
departamento, esa parte se sustituye por una redacción fija.
"""

from __future__ import annotations

import json

from nexova_shared.rfp import DEPARTMENTS, Department
from pydantic import BaseModel, ConfigDict, Field

from .conflicts import Disagreement
from .literal import unique, unsupported_figures
from .llm import COMMON_RULES, Model, ask, document_block
from .metadata import Metadata
from .orchestrate import Unmapped
from .workers import DepartmentFindings

AGENT = "synthesize"
MAX_ASKS = 8

SYSTEM = f"""\
Ayudas al equipo de ventas de Nexova a coordinar la respuesta a una solicitud de propuesta. Recibes el análisis ya validado, en \
JSON, y redactas qué hay que pedir a cada departamento.

Reglas:
- Un elemento en "workstreams" por cada departamento de "departments", con su mismo "department_id". Ninguno más.
- "request": una o dos frases con lo que ese departamento tiene que preparar para la propuesta, con los datos que ya se conocen.
- "asks": peticiones concretas al departamento (qué confirmar, qué estimar, qué decidir), de 2 a 5, sin repetir las preguntas \
abiertas, que se muestran aparte.
- "overview": dos o tres frases para Ventas: quién pide qué, para cuándo y qué es lo más importante que falta.
- No resuelvas los conflictos ni las preguntas abiertas. No comprometas plazos, precios ni recursos de Nexova.
- Usa solo los datos del JSON. No pongas nombres de responsables.

Devuelve: {{"overview": "...", "workstreams": [{{"department_id": "...", "request": "...", "asks": ["..."]}}]}}

{COMMON_RULES}"""


class _Workstream(BaseModel):
    model_config = ConfigDict(extra="ignore")

    department_id: str
    request: str = Field(min_length=1, max_length=1500)
    asks: list[str] = Field(default=[], max_length=20)


class SynthesizerOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    overview: str = Field(min_length=1, max_length=2000)
    workstreams: list[_Workstream] = Field(default=[], max_length=20)


class Assignee(BaseModel):
    model_config = ConfigDict(frozen=True)

    department: Department
    request: str
    asks: list[str]


class Synthesis(BaseModel):
    model_config = ConfigDict(frozen=True)

    overview: str
    workstreams: list[Assignee]


def _fallback_request(department: Department) -> str:
    return f"Preparar su parte de la propuesta: {department.contribution[0].lower()}{department.contribution[1:]}."


def _fallback_overview(metadata: Metadata, findings: list[DepartmentFindings]) -> str:
    client = metadata.client_name or "El cliente"
    services = "; ".join(service.rstrip(".") for service in metadata.services_requested) or "servicios sin concretar"
    involved = ", ".join(DEPARTMENTS[item.department_id].name for item in findings) or "ninguno"
    return f"{client} pide: {services}. Departamentos implicados: {involved}."


def synthesize(model: Model, metadata: Metadata, findings: list[DepartmentFindings], unmapped: list[Unmapped],
               conflicts: list[Disagreement], open_questions: list[str]) -> Synthesis:
    data = {
        "metadata": metadata.model_dump(mode="json"),
        "departments": [{
            "department_id": item.department_id.value,
            "name": DEPARTMENTS[item.department_id].name,
            "contribution": DEPARTMENTS[item.department_id].contribution,
            "key_aspects": [{"label": aspect.label, "value": aspect.value} for aspect in item.key_aspects],
            "open_questions": item.open_questions,
        } for item in findings],
        "unmapped_requests": [item.model_dump() for item in unmapped],
        "conflicts": [item.model_dump() for item in conflicts],
        "open_questions": open_questions,
    }
    known = json.dumps(data, ensure_ascii=False, indent=1)
    output = ask(model, AGENT, SYSTEM, document_block(known), SynthesizerOutput)
    written = {item.department_id.strip(): item for item in output.workstreams}
    assignees: list[Assignee] = []
    for item in findings:
        department = DEPARTMENTS[item.department_id]
        draft = written.get(item.department_id.value)
        request = " ".join(draft.request.split()) if draft and not unsupported_figures(draft.request, [known]) else _fallback_request(department)
        asks = [ask_for for ask_for in unique(draft.asks if draft else []) if not unsupported_figures(ask_for, [known])]
        assignees.append(Assignee(department=department, request=request, asks=asks[:MAX_ASKS]))
    overview = " ".join(output.overview.split())
    if unsupported_figures(overview, [known]):
        overview = _fallback_overview(metadata, findings)
    return Synthesis(overview=overview, workstreams=assignees)
