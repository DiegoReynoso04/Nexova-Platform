"""Paso 2: ¿es una solicitud de propuesta para Nexova?

Los dos errores no cuestan lo mismo: analizar de más son unas llamadas al modelo; descartar una RFP
de verdad, una venta. Por eso solo se descarta con una confianza de al menos
`DISCARD_MIN_CONFIDENCE`; con dudas, el análisis sigue y queda una pregunta abierta para Ventas.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from .llm import COMMON_RULES, Model, ask, document_block

AGENT = "classify"
DISCARD_MIN_CONFIDENCE = 0.7
UNSURE_QUESTION = "El clasificador no está seguro de que el documento sea una solicitud de propuesta: conviene confirmarlo con el cliente."

SYSTEM = f"""\
Clasificas los PDF que recibe el equipo de ventas de Nexova, una empresa que VENDE servicios de selección de personal, \
formación corporativa y outsourcing de atención al cliente.

Es una solicitud de propuesta (is_rfp = true) si un cliente potencial PIDE a Nexova una propuesta, un presupuesto o ayuda para \
contratar servicios. Vale igual un documento formal con referencia y plazos que un correo informal sin presupuesto ni estructura. \
También si pide algo que Nexova no ofrece: eso se decide después.

No lo es (is_rfp = false):
- un proveedor que quiere VENDER algo a Nexova (software, una demostración, publicidad);
- una factura, un contrato firmado o un albarán;
- un currículum o la candidatura de una persona a un empleo;
- un boletín, un documento interno o cualquier otro texto que no pide servicios.

La pregunta clave es quién pide y quién ofrece.

Devuelve: {{"is_rfp": true|false, "confidence": número de 0 a 1, "reason": "una o dos frases con lo que lo demuestra"}}

{COMMON_RULES}"""


class ClassifierOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    is_rfp: bool = Field(strict=True)
    confidence: float = Field(ge=0, le=1)
    reason: str = Field(min_length=1, max_length=1000)


class Classification(BaseModel):
    """`is_rfp` es la decisión tomada, no la del modelo: con dudas, se sigue."""

    model_config = ConfigDict(frozen=True)

    is_rfp: bool
    confidence: float
    reason: str
    open_questions: list[str] = []


def classify(model: Model, text: str) -> Classification:
    output = ask(model, AGENT, SYSTEM, document_block(text), ClassifierOutput)
    reason = " ".join(output.reason.split())
    if output.is_rfp or output.confidence >= DISCARD_MIN_CONFIDENCE:
        return Classification(is_rfp=output.is_rfp, confidence=output.confidence, reason=reason)
    return Classification(is_rfp=True, confidence=output.confidence, reason=reason, open_questions=[UNSURE_QUESTION])
