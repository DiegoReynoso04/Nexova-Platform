"""Evalúa sobre el test (2024-01..2025-12) el modelo de predicción de ventas congelado en el commit
43647cf y escribe `data/eval/sales_forecasting/metrics.json`.

Capa fina sobre `data/forecasting/sales_forecasting.py` (métricas y referencias). **No reentrena
nada:** lee la predicción y la banda de `predictions.csv` (comprueba que es la del commit congelado
por su SHA-256, con los finales de línea normalizados a LF), el diagnóstico de train de
`training_summary.json` y, solo aquí, los valores reales del test de `data/raw/nexova_sales.csv`.
Desde la raíz, con el entorno de la raíz, después de `scripts/train_sales_forecast.py`:

    uv run python scripts/evaluate_sales_forecast.py

`metrics.json` va sin redondear; la salida por consola redondea solo para leerla.
"""

from __future__ import annotations

import hashlib
import io
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "data" / "forecasting"))

import sales_forecasting as sf  # noqa: E402

DATASET = ROOT / "data" / "raw" / "nexova_sales.csv"
OUTPUT_DIR = ROOT / "data" / "eval" / "sales_forecasting"
PREDICTIONS = OUTPUT_DIR / "predictions.csv"
TRAINING_SUMMARY = OUTPUT_DIR / "training_summary.json"
METRICS = OUTPUT_DIR / "metrics.json"

FROZEN_MODEL_COMMIT = "43647cf"
FROZEN_PREDICTIONS_SHA256 = "6611290568ad48801616fe548644456985e880fe85908b9e2c75d12e18b3bf8e"
RANDOM_STATE = 42
PSI_REFERENCE_REPETITIONS = 10_000
EXPECTED_BAND_COVERAGE = 100 * (sf.BAND_QUANTILES[1] - sf.BAND_QUANTILES[0])  # P10–P90 → 80 %
MAIN_BASELINE = "mean_growth_2023"

# Qué es mejor en cada métrica, para `beats_baseline`. El sesgo se compara en valor absoluto.
LOWER_IS_BETTER = ("mse_usd2", "rmse_usd", "rmse_pct_of_mean", "mae_usd", "mape_pct", "abs_bias_usd")
HIGHER_IS_BETTER = ("k2_score_r2", "normalized_gini")

DEFINITIONS = {
    "mse_usd2": "Media de (pred − real)², en USD².",
    "rmse_usd": "Raíz del MSE, en USD.",
    "rmse_pct_of_mean": "RMSE / media del real del test × 100. Un «MSE en %» no tiene sentido (el MSE está en USD²); "
                        "por eso el error relativo se da como RMSE en % de la media.",
    "mae_usd": "Media de |pred − real|, en USD.",
    "mape_pct": "Media de |pred − real| / real × 100.",
    "bias_usd": "Media de pred − real, en USD: > 0 si la predicción se pasa, < 0 si se queda corta.",
    "bias_pct": "bias_usd / media del real del test × 100.",
    "k2_score_r2": "«K2 Score», tomado como el coeficiente de determinación R² = 1 − SS_res / SS_tot, con la media "
                   "del propio real del test (suposición, ver assumptions).",
    "normalized_gini": "Gini(real, pred) / Gini(real, real); Gini con los meses ordenados por predicción descendente "
                       "y desempate estable por fecha. 1 = mismo orden que el real, −1 = orden inverso. Solo mide el "
                       "orden, no el nivel.",
    "psi": "Σ (a − e) · ln(a / e) sobre 10 bins por deciles de la distribución esperada (train), con los extremos "
           "abiertos, cada bin cerrado por la derecha y ε = 1e-4 en los bins vacíos (sin renormalizar).",
    "band_coverage_pct": "% de meses del test con el real dentro de la banda, límites incluidos.",
    "rmse_z": "RMSE de z = log(y_t / y_{t-12}). Dentro de muestra y en CV: predicción de un paso sobre filas de "
              "train. En el test: el ẑ que el modelo predijo dentro de la recursión, log(ŷ_t / base_t), frente al "
              "z real; en 2025 la base del modelo es su predicción de 2024 y la del real, el real de 2024.",
}

ASSUMPTIONS = [
    "K2 Score = R² (coeficiente de determinación). El ticket dice «K2 Score»; no hay una métrica estándar con ese "
    "nombre y se toma R², pendiente de confirmar con el tech lead.",
    "PSI por línea de negocio no calculable: data/raw/nexova_sales.csv solo trae filas business_line = "
    "consolidated, así que no hay mezcla de líneas que comparar entre train y test. No se inventan datos.",
    "Evaluación principal recursiva a 24 meses desde 2023-12: es la única que responde a la pregunta del briefing "
    "(predecir los próximos meses sin conocerlos). La evaluación de un paso, que usaría valores reales del test "
    "como features, no forma parte de estas métricas.",
    "Las referencias solo usan train: «repetir 2023» repite los 12 meses de 2023 en 2024 y en 2025; "
    "«2023 × crecimiento medio de train» multiplica cada mes de 2023 por exp(k · z̄), con z̄ la media de los 84 z "
    "de train y k = 1 en 2024 y 2 en 2025.",
]


def _read_predictions() -> tuple[pd.DataFrame, str]:
    """`predictions.csv` del commit congelado; se niega si no es byte a byte el mismo (normalizado a LF)."""
    content = PREDICTIONS.read_bytes().replace(b"\r\n", b"\n")
    digest = hashlib.sha256(content).hexdigest()
    if digest != FROZEN_PREDICTIONS_SHA256:
        raise SystemExit(f"{PREDICTIONS.relative_to(ROOT).as_posix()} no es el del commit {FROZEN_MODEL_COMMIT} "
                         f"(SHA-256 {digest}); no se evalúa otra predicción")
    table = pd.read_csv(io.BytesIO(content), parse_dates=["month"]).set_index("month")
    table.index = pd.DatetimeIndex(table.index, freq="MS")
    expected = pd.date_range(sf.TEST_START, sf.LAST_MONTH, freq="MS")
    if not table.index.equals(expected):
        raise SystemExit("predictions.csv no cubre exactamente 2024-01..2025-12")
    return table, digest


def _metrics(actual: pd.Series, predicted: pd.Series) -> dict[str, float]:
    bias = sf.bias(actual, predicted)
    return {
        "mse_usd2": sf.mse(actual, predicted),
        "rmse_usd": sf.rmse(actual, predicted),
        "rmse_pct_of_mean": sf.rmse_pct_of_mean(actual, predicted),
        "mae_usd": sf.mae(actual, predicted),
        "mape_pct": sf.mape(actual, predicted),
        "bias_usd": bias,
        "bias_pct": sf.bias_pct(actual, predicted),
        "abs_bias_usd": abs(bias),
        "k2_score_r2": sf.r2(actual, predicted),
        "normalized_gini": sf.normalized_gini(actual, predicted),
    }


def _compare(model: dict[str, float], baseline: dict[str, float], name: str) -> dict:
    comparison, wins, loses, ties = {}, [], [], []
    for metric in LOWER_IS_BETTER + HIGHER_IS_BETTER:
        mine, theirs = model[metric], baseline[metric]
        better = "lower" if metric in LOWER_IS_BETTER else "higher"
        if mine == theirs:
            winner = "tie"
        elif (mine < theirs) == (better == "lower"):
            winner = "model"
        else:
            winner = "baseline"
        {"model": wins, "baseline": loses, "tie": ties}[winner].append(metric)
        comparison[metric] = {"model": mine, "baseline": theirs, "better": better, "winner": winner}
    return {"baseline": name, "wins": wins, "loses": loses, "ties": ties,
            "beats_on_every_metric": not loses and not ties, "comparison": comparison}


def _psi_reference(z_train: np.ndarray, n: int, observed: float) -> dict:
    """PSI «sin cambio real»: muestras de `n` valores sacadas con reemplazo de los propios z de
    train, comparadas con train. Es lo que da el PSI solo por tener `n` puntos. Con ε = 1e-4, cada
    bin vacío suma ≈ 0,69, y con 24 puntos en 10 bins suele haber alguno: por eso la referencia sale
    por encima de la aproximación asintótica (bins − 1)/n + (bins − 1)/m ≈ 0,48, que ignora los bins
    vacíos."""
    rng = np.random.default_rng(RANDOM_STATE)
    samples = [rng.choice(z_train, size=n, replace=True) for _ in range(PSI_REFERENCE_REPETITIONS)]
    values = np.array([sf.psi(z_train, sample) for sample in samples])
    empty_bins = [int((sf.psi_bin_counts(z_train, sample)[1] == 0).sum()) for sample in samples]
    return {
        "method": f"remuestreo con reemplazo de {n} valores de los {z_train.size} z de train, comparados con "
                  "train con el mismo PSI",
        "repetitions": PSI_REFERENCE_REPETITIONS,
        "random_state": RANDOM_STATE,
        "n_actual": n,
        "m_expected": int(z_train.size),
        "mean": float(values.mean()),
        "median": float(np.median(values)),
        "p90": float(np.quantile(values, 0.90)),
        "p95": float(np.quantile(values, 0.95)),
        "share_above_0_10": float(np.mean(values > 0.10)),
        "share_above_0_25": float(np.mean(values > 0.25)),
        "observed": observed,
        "share_at_or_below_observed": float(np.mean(values <= observed)),
        "mean_empty_bins": float(np.mean(empty_bins)),
        "asymptotic_approximation": (sf.PSI_BINS - 1) / n + (sf.PSI_BINS - 1) / z_train.size,
    }


def main() -> int:
    predictions, digest = _read_predictions()
    summary = json.loads(TRAINING_SUMMARY.read_text(encoding="utf-8"))
    frame = sf.load_sales(DATASET)
    train, test = sf.split_train_test(frame)
    history = train["revenue_usd"]
    actual = test["revenue_usd"]
    forecast = predictions["forecast_usd"]

    model = _metrics(actual, forecast)
    baselines = {
        "repeat_2023": _metrics(actual, sf.repeat_last_year_forecast(history, sf.TEST_START, sf.HORIZON)),
        MAIN_BASELINE: _metrics(actual, sf.mean_growth_forecast(history, sf.TEST_START, sf.HORIZON)),
    }
    coverage = {
        "official_residual_band_pct": sf.band_coverage(actual, predictions["band_low_usd"], predictions["band_high_usd"]),
        "trees_band_pct": sf.band_coverage(actual, predictions["trees_low_usd"], predictions["trees_high_usd"]),
        "expected_pct": EXPECTED_BAND_COVERAGE,
        "months": len(actual),
    }

    z_train = sf.yoy_log_ratio(history).dropna()
    z_test = sf.yoy_log_ratio(frame["revenue_usd"]).loc[sf.TEST_START:]
    z_hat = sf.implied_growth(forecast, history)
    first_year = z_test.index < sf.TEST_START + pd.DateOffset(months=12)
    psi_z = sf.psi(z_train, z_test)
    psi = {
        "revenue_usd_train_vs_test": sf.psi(history, actual),
        "revenue_usd_test_empty_bins": int((sf.psi_bin_counts(history, actual)[1] == 0).sum()),
        "z_train_vs_test": psi_z,
        "z_test_empty_bins": int((sf.psi_bin_counts(z_train, z_test)[1] == 0).sum()),
        "z_no_shift_reference": _psi_reference(z_train.to_numpy(), len(z_test), psi_z),
        "thresholds_note": "Los umbrales habituales (0,1 estable, 0,25 cambio importante) suponen muestras grandes. "
                           "Con 24 meses en 10 bins (2,4 meses esperados por bin) el ruido de muestreo solo ya da un "
                           "PSI de ese orden: z_no_shift_reference dice cuánto. El PSI de revenue_usd lo domina la "
                           "tendencia (el test está por encima de casi todo train) y por eso el target es z.",
        "psi_business_line_mix": None,
        "psi_business_line_mix_reason": "El CSV solo trae filas business_line = consolidated: no hay mezcla de "
                                        "líneas que comparar entre train y test.",
    }
    memorization = {
        "rmse_z_in_sample_train": summary["rmse_z_in_sample_train"],
        "rmse_z_cv_train": summary["rmse_z_cv_train"],
        "rmse_z_test_recursive": sf.rmse(z_test, z_hat),
        "rmse_z_test_recursive_h1_12": sf.rmse(z_test[first_year], z_hat[first_year]),
        "ratio_in_sample_to_cv": summary["rmse_z_in_sample_train"] / summary["rmse_z_cv_train"],
        "ratio_in_sample_to_test": summary["rmse_z_in_sample_train"] / sf.rmse(z_test, z_hat),
        "note": "Dentro de muestra y CV son de un paso sobre train; el test es recursivo (ver definitions.rmse_z). "
                "En h 1–12 la base de ẑ y la del z real es la misma (el real de 2023).",
    }

    result = {
        "description": "Métricas sobre el test (2024-01..2025-12) del modelo de predicción de ventas de Nexova.",
        "model_commit": FROZEN_MODEL_COMMIT,
        "predictions_sha256_lf": digest,
        "evaluation": "recursiva a 24 meses desde 2023-12 (predicción de predictions.csv); sin reentrenar",
        "test_period": {"first_month": f"{actual.index[0]:%Y-%m}", "last_month": f"{actual.index[-1]:%Y-%m}",
                        "months": len(actual)},
        "test_mean_revenue_usd": float(actual.mean()),
        "best_params": summary["best_params"],
        "definitions": DEFINITIONS,
        "assumptions": ASSUMPTIONS,
        "model": model,
        "baselines": baselines,
        "beats_baseline": _compare(model, baselines[MAIN_BASELINE], MAIN_BASELINE),
        "beats_repeat_2023": _compare(model, baselines["repeat_2023"], "repeat_2023"),
        "band_coverage": coverage,
        "psi": psi,
        "memorization_check": memorization,
    }
    METRICS.write_text(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
                       encoding="utf-8", newline="\n")

    rows = {"modelo (RF recursivo)": model, "repetir 2023": baselines["repeat_2023"],
            "2023 × crec. medio": baselines[MAIN_BASELINE]}
    print(f"Test 2024-01..2025-12 ({len(actual)} meses), modelo del commit {FROZEN_MODEL_COMMIT}; "
          f"media del real {actual.mean():,.2f} USD\n")
    print(f"{'':<24}{'RMSE %':>8}{'MAPE %':>8}{'MAE USD':>12}{'sesgo USD':>12}{'sesgo %':>9}{'R²':>8}{'Gini':>8}")
    for name, m in rows.items():
        print(f"{name:<24}{m['rmse_pct_of_mean']:>8.2f}{m['mape_pct']:>8.2f}{m['mae_usd']:>12,.0f}"
              f"{m['bias_usd']:>12,.0f}{m['bias_pct']:>9.2f}{m['k2_score_r2']:>8.3f}{m['normalized_gini']:>8.3f}")
    verdict = result["beats_baseline"]
    print(f"\nFrente a «2023 × crecimiento medio»: gana en {verdict['wins'] or 'ninguna'}; "
          f"pierde en {verdict['loses'] or 'ninguna'}")
    print(f"\nCobertura (esperada ≈ {EXPECTED_BAND_COVERAGE:.0f} %): banda oficial "
          f"{coverage['official_residual_band_pct']:.1f} %, banda de los árboles {coverage['trees_band_pct']:.1f} %")
    reference = psi["z_no_shift_reference"]
    print(f"\nPSI revenue_usd train → test: {psi['revenue_usd_train_vs_test']:.3f} "
          f"({psi['revenue_usd_test_empty_bins']} bins vacíos de 10)")
    print(f"PSI z train → test: {psi_z:.3f} ({psi['z_test_empty_bins']} bins vacíos de 10)")
    print(f"   sin cambio real (n=24, m={reference['m_expected']}, {reference['repetitions']} repeticiones): "
          f"media {reference['mean']:.3f}, mediana {reference['median']:.3f}, P95 {reference['p95']:.3f}, "
          f"bins vacíos de media {reference['mean_empty_bins']:.2f}; el observado queda en el percentil "
          f"{100 * reference['share_at_or_below_observed']:.1f} (aprox. asintótica sin bins vacíos: "
          f"{reference['asymptotic_approximation']:.3f})")
    print(f"\nRMSE de z: train dentro de muestra {memorization['rmse_z_in_sample_train']:.4f} · CV en train "
          f"{memorization['rmse_z_cv_train']:.4f} · test recursivo {memorization['rmse_z_test_recursive']:.4f} "
          f"(h 1–12: {memorization['rmse_z_test_recursive_h1_12']:.4f})")
    print(f"\nEscrito: {METRICS.relative_to(ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # la consola de Windows (cp1252) rompe las tildes
    sys.exit(main())
