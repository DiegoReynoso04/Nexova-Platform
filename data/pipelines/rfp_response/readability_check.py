"""Evaluador de legibilidad, sin LLM: py-readability-metrics con una fórmula para español.

Las fórmulas de la librería están calibradas para inglés. Con su Flesch, los documentos comerciales
de Nexova (`docs/company-knowledge-base/`) sacan entre -0,2 y 30: «incomprensible». Por eso se usan
los datos que mide la librería (palabras por frase y sílabas por palabra) en la fórmula de
Fernández Huerta, la adaptación de Flesch al español:

    206,84 - 60 · sílabas por palabra - 1,02 · palabras por frase

`MIN_SCORE = 50` es el límite de su banda «difícil» (30-50, nivel universitario). Una propuesta
comercial la leen personas de compras y de negocio: puede ser algo densa, no académica. Con ese
umbral, los cuatro documentos comerciales de Nexova pasan (53-77) y un texto burocrático, no (-31).
"""

from __future__ import annotations

import warnings

from app.modules.rfp.evaluation import ReadabilityResult
from nexova_shared.rfp import FailureCause
from rfp_intake.errors import PipelineError

MIN_SCORE = 50.0
# Lo exige la librería: con menos, sus medias no significan nada.
MIN_WORDS = 100
# Para el consejo, no para el veredicto: qué recortar primero.
LONG_SENTENCE_WORDS = 22


class ReadabilityUnavailableError(PipelineError):
    """Faltan los datos de NLTK en este entorno: es un fallo nuestro, no del borrador."""

    cause = FailureCause.CONFIG


def _decimal(value: float) -> str:
    return f"{value:.1f}".replace(".", ",")


def evaluate_readability(text: str) -> ReadabilityResult:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # la librería trae secuencias de escape obsoletas
        from readability import Readability  # noqa: PLC0415

        words = len(text.split())
        try:
            statistics = Readability(text).statistics() if words else None
        except LookupError:
            raise ReadabilityUnavailableError("the NLTK tokenizer data (punkt_tab) is missing") from None
    if statistics is None or statistics["num_words"] < MIN_WORDS:
        return ReadabilityResult(passed=False, score=None, details=(
            f"El texto es demasiado corto para medir su legibilidad: hacen falta al menos {MIN_WORDS} palabras. "
            "Desarrolla el alcance y el modo de trabajo sin añadir datos nuevos."))
    sentence, syllables = statistics["avg_words_per_sentence"], statistics["avg_syllables_per_word"]
    score = round(206.84 - 60 * syllables - 1.02 * sentence, 1)
    measured = f"Fernández Huerta {_decimal(score)} (mínimo {_decimal(MIN_SCORE)}); {_decimal(sentence)} palabras por frase."
    if score >= MIN_SCORE:
        return ReadabilityResult(passed=True, score=score, details=measured)
    advice = (f"Divide las frases largas: apunta a menos de {LONG_SENTENCE_WORDS} palabras." if sentence > LONG_SENTENCE_WORDS
              else "Usa palabras más cortas y corrientes.")
    return ReadabilityResult(passed=False, score=score, details=f"{measured} {advice}")
