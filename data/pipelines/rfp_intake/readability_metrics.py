"""Paso 4, sin LLM: legibilidad del documento con py-readability-metrics.

Las fórmulas piden al menos 100 palabras y están calibradas para inglés: en una RFP en español
son orientativas. Si no se pueden calcular, quedan a `None` con el motivo; el análisis no se para.
Los datos de NLTK (`punkt_tab`) van en la imagen; aquí nunca se descargan.
"""

from __future__ import annotations

import warnings

TOO_SHORT = "El documento es demasiado corto para calcular la legibilidad (hacen falta al menos 100 palabras)."
MISSING_DATA = "No se ha podido calcular la legibilidad: faltan los datos de NLTK (punkt_tab) en este entorno."
NOT_COMPUTED = "No se ha podido calcular la legibilidad de este documento."
DISCARDED = "No se calcula: el documento se descartó."


def measure_readability(text: str) -> tuple[dict[str, float] | None, str | None]:
    """`(métricas, motivo)`: uno de los dos es siempre `None`."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # la librería trae secuencias de escape obsoletas
        from readability import Readability  # noqa: PLC0415
        from readability.exceptions import ReadabilityException  # noqa: PLC0415

        try:
            analysed = Readability(text)
            return {
                "flesch_kincaid_grade": round(analysed.flesch_kincaid().score, 2),
                "gunning_fog": round(analysed.gunning_fog().score, 2),
                "flesch_reading_ease": round(analysed.flesch().score, 2),
            }, None
        except ReadabilityException:
            return None, TOO_SHORT
        except LookupError:
            return None, MISSING_DATA
        except (ArithmeticError, ValueError):
            return None, NOT_COMPUTED
