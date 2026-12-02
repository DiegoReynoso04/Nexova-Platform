"""Dibuja `data/eval/sales_forecasting/forecast_test.png`: la predicción recursiva de 2024-01..2025-12
con su banda oficial P10–P90 frente al real del test, con 2022–2023 de train como contexto.

Capa fina, sin reentrenar ni recalcular métricas: lee `predictions.csv`, `metrics.json` (comprueba
que es la evaluación de ese mismo `predictions.csv`) y el real de `data/raw/nexova_sales.csv`. Desde la
raíz, con el entorno de la raíz, después de `scripts/evaluate_sales_forecast.py`:

    uv run python scripts/plot_sales_forecast.py

Reproducible: backend Agg, fuente DejaVu Sans (la de matplotlib) y PNG sin metadatos variables
(`Software`), así que dos ejecuciones dan el mismo archivo byte a byte. La banda de los árboles no
se dibuja: es solo de comparación (ver `data/forecasting/README.es.md`).
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "data" / "forecasting"))

import sales_forecasting as sf  # noqa: E402

DATASET = ROOT / "data" / "raw" / "nexova_sales.csv"
OUTPUT_DIR = ROOT / "data" / "eval" / "sales_forecasting"
PREDICTIONS = OUTPUT_DIR / "predictions.csv"
METRICS = OUTPUT_DIR / "metrics.json"
FIGURE = OUTPUT_DIR / "forecast_test.png"
CONTEXT_START = pd.Timestamp("2022-01-01")

# Paleta de referencia de la skill de visualización: una sola serie de color (azul, slot 1) para la
# predicción; el real va en tinta de texto y el contexto de train, en gris recesivo.
TEXT_PRIMARY = "#191919"
TEXT_SECONDARY = "#666666"
CONTEXT_GRAY = "#b3b3b3"
GRID_GRAY = "#e6e6e6"
FORECAST_BLUE = "#257de0"
BAND_BLUE = "#cce3fd"
MONTHS_ES = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")


def _usd(value: float, _position=None) -> str:
    """Eje Y legible: 900 k, 1,1 M (coma decimal)."""
    if abs(value) >= 1e6:
        return f"{value / 1e6:.2f}".rstrip("0").rstrip(".").replace(".", ",") + " M"
    return f"{value / 1e3:.0f} k"


def _month(value: float, _position=None) -> str:
    date = mdates.num2date(value)
    return f"{MONTHS_ES[date.month - 1]} {date.year}"


def _thousands(value: float) -> str:
    return f"{value:,.0f}".replace(",", ".")


def _decimal(value: float, digits: int = 2) -> str:
    return f"{value:.{digits}f}".replace(".", ",")


def main() -> int:
    predictions_bytes = PREDICTIONS.read_bytes().replace(b"\r\n", b"\n")
    metrics = json.loads(METRICS.read_text(encoding="utf-8"))
    if hashlib.sha256(predictions_bytes).hexdigest() != metrics["predictions_sha256_lf"]:
        raise SystemExit("metrics.json no es la evaluación de este predictions.csv: ejecuta antes la evaluación")
    predictions = pd.read_csv(PREDICTIONS, parse_dates=["month"]).set_index("month")
    revenue = sf.load_sales(DATASET)["revenue_usd"]
    context = revenue.loc[CONTEXT_START:sf.TEST_START]  # hasta 2024-01 para que la línea no se corte
    actual = revenue.loc[sf.TEST_START:]

    model = metrics["model"]
    coverage = metrics["band_coverage"]
    inside = round(coverage["official_residual_band_pct"] * coverage["months"] / 100)

    plt.rcParams.update({"font.family": "DejaVu Sans", "svg.hashsalt": "nexova", "axes.titlelocation": "left"})
    fig, ax = plt.subplots(figsize=(11, 5.6), dpi=150)
    ax.fill_between(predictions.index, predictions["band_low_usd"], predictions["band_high_usd"],
                    color=BAND_BLUE, linewidth=0, label="Banda P10–P90 (errores del backtest en train)", zorder=1)
    ax.plot(context.index, context.to_numpy(), color=CONTEXT_GRAY, linewidth=1.5,
            solid_capstyle="round", label="Real 2022–2023 (entrenamiento, contexto)", zorder=2)
    ax.plot(predictions.index, predictions["forecast_usd"], color=FORECAST_BLUE, linewidth=1.5,
            solid_joinstyle="round", solid_capstyle="round", label="Predicción recursiva a 24 meses", zorder=3)
    ax.plot(actual.index, actual.to_numpy(), color=TEXT_PRIMARY, linewidth=1.5, marker="o", markersize=4,
            markeredgecolor="white", markeredgewidth=1, label="Real 2024–2025 (prueba)", zorder=4)

    ax.axvline(sf.TEST_START, color=TEXT_SECONDARY, linewidth=1, zorder=0)
    ax.annotate("inicio de la prueba\n(el modelo no ha visto estos meses)", xy=(sf.TEST_START, 1.0),
                xycoords=("data", "axes fraction"), xytext=(6, -4), textcoords="offset points",
                ha="left", va="top", fontsize=9, color=TEXT_SECONDARY)

    ax.yaxis.set_major_formatter(FuncFormatter(_usd))
    ax.xaxis.set_major_locator(mdates.MonthLocator(bymonth=(1, 7)))
    ax.xaxis.set_major_formatter(FuncFormatter(_month))
    ax.set_xlim(CONTEXT_START - pd.DateOffset(days=15), predictions.index[-1] + pd.DateOffset(days=15))
    ax.set_ylabel("Ingresos mensuales (USD)", color=TEXT_SECONDARY, fontsize=10)
    ax.grid(axis="y", color=GRID_GRAY, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(GRID_GRAY)
    ax.tick_params(colors=TEXT_SECONDARY, labelsize=9, length=0)

    fig.suptitle("Ingresos mensuales de Nexova: predicción de 2024–2025 frente al real",
                 x=0.08, ha="left", fontsize=14, color=TEXT_PRIMARY, fontweight="bold")
    ax.set_title(f"Error medio (MAE) {_thousands(model['mae_usd'])} USD/mes · MAPE {_decimal(model['mape_pct'])} % · "
                 f"la banda contiene {inside} de {coverage['months']} meses · modelo del commit {metrics['model_commit']}",
                 fontsize=10, color=TEXT_SECONDARY, pad=10)
    # Hueco libre arriba a la izquierda (2022-2023 no pasa de 1,08 M): la leyenda no tapa ningún dato.
    top = max(predictions["band_high_usd"].max(), revenue.loc[CONTEXT_START:].max())
    ax.set_ylim(top=top * 1.12)
    legend = ax.legend(loc="upper left", frameon=False, fontsize=9, labelcolor=TEXT_PRIMARY)
    legend.set_zorder(5)
    fig.subplots_adjust(left=0.08, right=0.98, top=0.86, bottom=0.1)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIGURE, dpi=150, facecolor="white", metadata={"Software": None})
    plt.close(fig)
    print(f"Escrito: {FIGURE.relative_to(ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # la consola de Windows (cp1252) rompe las tildes
    sys.exit(main())
