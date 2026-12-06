"""Diagnóstico del ajuste del modelo de predicción de ventas congelado en el commit 43647cf, solo con
el set de entrenamiento: validación cruzada temporal de un paso, referencias, suelo de ruido,
etiqueta según los criterios, curva de aprendizaje, estabilidad y las medidas de los residuos.

Método y criterios (escritos antes de calcular): `data/eval/evaluation_report.md`. Capa fina sobre
`data/forecasting/sales_forecast_evaluation.py`; el modelo es el `make_pipeline` de
`scripts/train_sales_forecast.py` con los hiperparámetros de `training_summary.json`. Desde la raíz,
con el entorno de la raíz:

    uv run python scripts/diagnose_sales_forecast.py

Escribe `data/eval/sales_forecasting/fit_diagnosis.json` (sin redondear) y `learning_curve.png`
(reproducible byte a byte: backend Agg, DejaVu Sans y sin metadatos variables).

**No usa el test:** el CSV se valida completo con `load_sales` (los 120 meses del briefing), pero el
test se descarta en la línea siguiente y ninguna función recibe un mes posterior a 2023-12 (lo
comprueba una guarda). Antes de calcular nada, el script se detiene si los hiperparámetros no son los
congelados o si los folds 2–5 no reproducen el RMSE de `z` por fold y la referencia publicados en
`training_summary.json`. No prueba ninguna acción correctiva (eso es el paso siguiente).
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402
from sklearn.dummy import DummyRegressor  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "data" / "forecasting"))
sys.path.insert(0, str(ROOT / "scripts"))

import sales_forecast_evaluation as ev  # noqa: E402
import sales_forecasting as sf  # noqa: E402
from train_sales_forecast import N_ESTIMATORS, RANDOM_STATE, make_pipeline  # noqa: E402

DATASET = ROOT / "data" / "raw" / "nexova_sales.csv"
OUTPUT_DIR = ROOT / "data" / "eval" / "sales_forecasting"
TRAINING_SUMMARY = OUTPUT_DIR / "training_summary.json"
DIAGNOSIS = OUTPUT_DIR / "fit_diagnosis.json"
FIGURE = OUTPUT_DIR / "learning_curve.png"

FROZEN_COMMIT = "43647cf"
FROZEN_PARAMS = {"max_depth": 2, "max_features": 1.0, "min_samples_leaf": 2}
GUARD_RTOL = 1e-9
# Decisiones posteriores a ver los resultados (del usuario; evaluation_report.md, «Aclaraciones
# posteriores a los resultados»). Las reglas de las secciones 9 y 10 no cambian.
DECISION_DATE = "2026-12-06"
FINAL_LABEL = "overfitting leve (de varianza)"
G_EXPECTED_RANGE = (1.09, 1.33)  # sección 9: brecha esperable sin sobreajuste con n = 36–60 y p ≈ 5–10
ACTION_MIN_WINS = 4  # sección 11: al menos 4 de 5 folds (también en la versión cruzada, aclaración 13.3)
SEEDS = tuple(range(10))
METRIC_COLUMNS = ("rmse_z", "mae_z", "bias_z", "rmse_usd", "mae_usd", "bias_usd",
                  "rmse_pct_of_mean", "mae_pct_of_mean", "bias_pct_of_mean")

# Paleta de referencia de la skill de visualización (validada: azul y naranja pasan las comprobaciones
# de color; el naranja no llega a 3:1 de contraste, así que las dos líneas llevan etiqueta directa).
TEXT_PRIMARY = "#191919"
TEXT_SECONDARY = "#666666"
GRID_GRAY = "#e6e6e6"
FLOOR_GRAY = "#ececec"
VALIDATION_BLUE = "#257de0"
TRAIN_ORANGE = "#f47230"


def frozen_model(seed: int = RANDOM_STATE):
    """El `Pipeline` de `train_sales_forecast.py` con los hiperparámetros congelados (y otra semilla
    solo en el análisis de semillas)."""
    params = {f"model__{key}": value for key, value in FROZEN_PARAMS.items()}
    return make_pipeline().set_params(**params, model__random_state=seed)


def _clean(value):
    """Para `json.dumps(allow_nan=False)`: NaN → null, fechas → «YYYY-MM», numpy → Python."""
    if isinstance(value, dict):
        return {str(key): _clean(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean(item) for item in value]
    if isinstance(value, pd.Timestamp):
        return f"{value:%Y-%m}"
    if isinstance(value, (np.bool_, bool)):
        return bool(value)
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating, float)):
        return None if math.isnan(value) else float(value)
    return value


def _records(frame: pd.DataFrame) -> list[dict]:
    return [_clean(row) for row in frame.to_dict(orient="records")]


def _guards(summary: dict, X: pd.DataFrame, y: pd.Series, revenue: pd.Series, folds: list) -> dict:
    """Se detiene si algo no es lo congelado. Devuelve lo comprobado."""
    if summary["best_params"] != FROZEN_PARAMS:
        raise SystemExit(f"hiperparámetros distintos de los congelados: {summary['best_params']}")
    model = frozen_model()["model"]
    if (summary["n_estimators"], summary["random_state"]) != (N_ESTIMATORS, RANDOM_STATE) \
            or (model.n_estimators, model.random_state, model.n_jobs) != (500, 42, 1):
        raise SystemExit("n_estimators, random_state o n_jobs distintos de los congelados")
    if revenue.index[-1] != sf.TRAIN_END or len(revenue) != sf.TRAIN_MONTHS:
        raise SystemExit("la serie del diagnóstico no es exactamente 2016-01..2023-12")
    if X.index[-1] > sf.TRAIN_END or len(X) != summary["train_rows"]:
        raise SystemExit("las filas de entrenamiento no son las 72 de train")

    grid_folds = folds[1:]
    _, predictions = ev.cross_validate(frozen_model, X, y, grid_folds)
    rmse = ev.fold_metrics(predictions, revenue).query("role == 'validation'")["rmse_z"].to_numpy()
    expected = np.asarray(summary["rmse_z_cv_train_folds"], dtype=float)
    if not np.allclose(rmse, expected, rtol=GUARD_RTOL, atol=0):
        raise SystemExit(f"los folds 2–5 no reproducen rmse_z_cv_train_folds: {rmse} frente a {expected}")
    _, dummy = ev.cross_validate(DummyRegressor, X, y, grid_folds)
    dummy_rmse = ev.pooled_rmse(ev.fold_metrics(dummy, revenue).query("role == 'validation'")["rmse_z"])
    if not math.isclose(dummy_rmse, summary["rmse_z_cv_train_mean_baseline"], rel_tol=GUARD_RTOL):
        raise SystemExit(f"la referencia no reproduce rmse_z_cv_train_mean_baseline: {dummy_rmse}")
    return {
        "hyperparameters": FROZEN_PARAMS | {"n_estimators": N_ESTIMATORS, "random_state": RANDOM_STATE},
        "last_month_used": revenue.index[-1],
        "folds_2_5_rmse_z": rmse.tolist(),
        "folds_2_5_rmse_z_published": expected.tolist(),
        "folds_2_5_max_abs_difference": float(np.max(np.abs(rmse - expected))),
        "dummy_folds_2_5_pooled_rmse_z": dummy_rmse,
        "dummy_published": summary["rmse_z_cv_train_mean_baseline"],
        "tolerance_rtol": GUARD_RTOL,
    }


def _aggregates(metrics: pd.DataFrame, role: str) -> dict:
    """Media ± desviación por métrica, folds 1–5 y 2–5, y el RMSE de `z` conjunto."""
    rows = metrics[metrics["role"] == role].set_index("fold")
    out = {}
    for name, folds in (("folds_1_5", [1, 2, 3, 4, 5]), ("folds_2_5", [2, 3, 4, 5])):
        part = rows.loc[folds]
        out[name] = {column: ev.fold_summary(part[column]) for column in METRIC_COLUMNS}
        out[name]["pooled_rmse_z"] = ev.pooled_rmse(part["rmse_z"])
        out[name]["rmse_to_mae_z"] = ev.fold_summary(part["rmse_z"] / part["mae_z"])
        out[name]["rmse_to_mae_usd"] = ev.fold_summary(part["rmse_usd"] / part["mae_usd"])
    return out


def _with_ratios(metrics: pd.DataFrame) -> pd.DataFrame:
    return metrics.assign(rmse_to_mae_z=metrics["rmse_z"] / metrics["mae_z"],
                          rmse_to_mae_usd=metrics["rmse_usd"] / metrics["mae_usd"])


def _stability(model_metrics, dummy_metrics, persistence_metrics, predictions, revenue, panel) -> dict:
    val = model_metrics[model_metrics["role"] == "validation"].set_index("fold")
    dummy = dummy_metrics[dummy_metrics["role"] == "validation"].set_index("fold")
    persistence = persistence_metrics[persistence_metrics["role"] == "validation"].set_index("fold")
    out = {"validation_rmse_z": {}}
    for name, folds in (("folds_1_5", [1, 2, 3, 4, 5]), ("folds_2_5", [2, 3, 4, 5])):
        summary = ev.fold_summary(val.loc[folds, "rmse_z"])
        out["validation_rmse_z"][name] = summary | {"range": summary["max"] - summary["min"]}
    out["wins_vs_dummy"] = [int(fold) for fold in val.index if val.loc[fold, "rmse_z"] < dummy.loc[fold, "rmse_z"]]
    out["wins_vs_persistence"] = [int(fold) for fold in val.index
                                  if val.loc[fold, "rmse_z"] < persistence.loc[fold, "rmse_z"]]

    worst = int(val["rmse_z"].idxmax())
    rows = predictions[(predictions["fold"] == worst) & (predictions["role"] == "validation")].copy()
    rows["month"] = pd.DatetimeIndex(rows["month"])
    rows["error_z"] = rows["z_hat"] - rows["z"]
    rows["squared_error"] = rows["error_z"] ** 2
    rows["share_of_sse"] = rows["squared_error"] / rows["squared_error"].sum()
    rows["group"] = rows["month"].dt.month.map(ev.MONTH_GROUP)
    groups = rows.groupby("group")
    by_group = {group: {"months": int(len(part)), "share_of_sse": float(part["share_of_sse"].sum()),
                        "rmse_z": float(np.sqrt(part["squared_error"].mean()))} for group, part in groups}

    z = sf.yoy_log_ratio(revenue).dropna()
    augusts = z[z.index.month == 8]
    worst_year = int(rows["month"].dt.year.iloc[0])
    worst_august = float(augusts.loc[f"{worst_year}-08-01"])
    others = augusts.drop(pd.Timestamp(f"{worst_year}-08-01"))
    yearly = z.groupby(z.index.year).mean()
    overall = float(z.mean())
    phase = {int(year): ("alto" if value > overall else "bajo") for year, value in yearly.items()}
    phase_rmse = {label: float(val.loc[[f for f in val.index if phase[int(val.loc[f, 'first_month'].year)] == label],
                                       "rmse_z"].mean())
                  for label in ("alto", "bajo")}

    out["worst_fold"] = {
        "fold": worst,
        "validation_year": worst_year,
        "rmse_z": float(val.loc[worst, "rmse_z"]),
        "by_month": _records(rows[["month", "group", "z", "z_hat", "error_z", "squared_error", "share_of_sse"]]),
        "by_group": by_group,
        "august_z": worst_august,
        "august_z_other_train_years": {f"{month:%Y}": float(value) for month, value in others.items()},
        "august_z_other_mean": float(others.mean()),
        "august_z_other_sd": float(others.std(ddof=1)),
        "august_z_standardized": float((worst_august - others.mean()) / others.std(ddof=1)),
        "august_error_z": float(rows.loc[rows["month"].dt.month == 8, "error_z"].iloc[0]),
    }
    out["alternation"] = {
        "yearly_mean_z": {str(year): float(value) for year, value in yearly.items()},
        "overall_mean_z": overall,
        "phase_by_year": {str(year): label for year, label in phase.items()},
        "worst_fold_phase": phase[worst_year],
        "mean_validation_rmse_z_by_phase": phase_rmse,
    }
    out["curve_spread_at_fixed_n"] = {str(int(row.size)): {"sd_val": row.sd_val, "sd_train": row.sd_train}
                                      for row in panel.itertuples()}
    return out


def _seeds(X, y, revenue, folds) -> dict:
    per_seed = []
    for seed in SEEDS:
        _, predictions = ev.cross_validate(lambda seed=seed: frozen_model(seed), X, y, folds)
        metrics = ev.fold_metrics(predictions, revenue)
        val = metrics[metrics["role"] == "validation"].sort_values("fold")["rmse_z"].to_numpy()
        train = metrics[metrics["role"] == "train"].sort_values("fold")["rmse_z"].to_numpy()
        e_val, e_tr = ev.pooled_rmse(val), float(train.mean())
        per_seed.append({"seed": seed, "e_val": e_val, "e_tr": e_tr, "g": e_val / e_tr,
                         "validation_rmse_z_by_fold": val.tolist()})
    matrix = np.array([item["validation_rmse_z_by_fold"] for item in per_seed])
    return {
        "seeds": list(SEEDS),
        "per_seed": per_seed,
        "e_val": ev.fold_summary([item["e_val"] for item in per_seed]),
        "e_tr": ev.fold_summary([item["e_tr"] for item in per_seed]),
        "g": ev.fold_summary([item["g"] for item in per_seed]),
        "sd_across_seeds_by_fold": {str(fold): float(sd) for fold, sd in zip(range(1, 6), matrix.std(axis=0, ddof=1))},
    }


def _comma(value: float, digits: int = 3) -> str:
    return f"{value:.{digits}f}".replace(".", ",")


def _plot(panel: pd.DataFrame, extension: pd.DataFrame, floor: dict, dummy: float, e_val: float) -> None:
    plt.rcParams.update({"font.family": "DejaVu Sans", "svg.hashsalt": "nexova", "axes.titlelocation": "left"})
    fig, ax = plt.subplots(figsize=(10, 5.8), dpi=150)

    ax.axhspan(floor["f_low"], floor["f_high"], color=FLOOR_GRAY, linewidth=0, zorder=0,
               label="Suelo de ruido estimado en train [σ̂, √2·σ̂]")
    ax.axhline(dummy, color=TEXT_SECONDARY, linewidth=1, linestyle=(0, (4, 3)), zorder=1,
               label="Referencia: media de z (DummyRegressor), validación de 5 folds")

    sizes = panel["size"].to_numpy()
    for column, color, label in (("val", VALIDATION_BLUE, "Validación (media de 3 folds ± 1 desviación)"),
                                 ("train", TRAIN_ORANGE, "Train, dentro de muestra (media ± 1 desviación)")):
        mean, sd = panel[f"mean_{column}"].to_numpy(), panel[f"sd_{column}"].to_numpy()
        ax.fill_between(sizes, mean - sd, mean + sd, color=color, alpha=0.16, linewidth=0, zorder=2)
        ax.plot(sizes, mean, color=color, linewidth=2, marker="o", markersize=8, markeredgecolor="white",
                markeredgewidth=2, solid_capstyle="round", label=label, zorder=3)
        above = column == "val"  # la etiqueta de train va debajo de su línea, fuera de la banda del suelo
        ax.annotate("Validación" if above else "Train", xy=(sizes[-1], mean[-1]), xytext=(-8, 10 if above else -12),
                    textcoords="offset points", ha="right", va="bottom" if above else "top", fontsize=9,
                    color=TEXT_PRIMARY, zorder=6)

    for row in extension.itertuples():
        for column, color in (("val", VALIDATION_BLUE), ("train", TRAIN_ORANGE)):
            mean, sd = getattr(row, f"mean_{column}"), getattr(row, f"sd_{column}")
            ax.errorbar(row.size, mean, yerr=None if math.isnan(sd) else sd, color=color, marker="D",
                        markersize=8, markerfacecolor="white", markeredgewidth=2, linewidth=0, elinewidth=1.5,
                        capsize=4, zorder=4)
        folds = int(row.n_folds)
        ax.annotate(f"{folds} fold{'s' if folds > 1 else ''}", xy=(row.size, row.mean_val), xytext=(10, 0),
                    textcoords="offset points", va="center", fontsize=9, color=TEXT_SECONDARY)
    ax.plot([], [], color=TEXT_SECONDARY, marker="D", markerfacecolor="white", markeredgewidth=2, linewidth=0,
            label="Extensión: 48 meses (bloques 2022–2023) y 60 meses (2023)")

    ax.set_xticks([*sizes, *extension["size"].to_numpy()])
    ax.set_xlim(8, 66)
    ax.set_xlabel("Meses de entrenamiento (n), los inmediatamente anteriores a cada bloque de validación",
                  color=TEXT_SECONDARY, fontsize=10)
    ax.set_ylabel("RMSE de z a un paso  (0,01 ≈ 1 % de error relativo)", color=TEXT_SECONDARY, fontsize=10)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda value, _pos: _comma(value)))
    ax.set_ylim(bottom=0)
    ax.grid(axis="y", color=GRID_GRAY, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(GRID_GRAY)
    ax.tick_params(colors=TEXT_SECONDARY, labelsize=9, length=0)

    fig.suptitle("Curva de aprendizaje del modelo de ventas (solo train, 2018–2023)",
                 x=0.08, ha="left", fontsize=14, color=TEXT_PRIMARY, fontweight="bold")
    ax.set_title(f"Panel principal: bloques de validación 2021, 2022 y 2023 · modelo del commit {FROZEN_COMMIT}\n"
                 f"RMSE de z en la validación cruzada de 5 folds: {_comma(e_val, 4)}",
                 loc="left", fontsize=10, color=TEXT_SECONDARY, pad=10, linespacing=1.4)
    legend = ax.legend(loc="lower right", frameon=True, facecolor="white", edgecolor="white", framealpha=0.9,
                       fontsize=8.5, labelcolor=TEXT_PRIMARY)
    legend.set_zorder(7)
    fig.subplots_adjust(left=0.09, right=0.97, top=0.83, bottom=0.11)
    fig.savefig(FIGURE, dpi=150, facecolor="white", metadata={"Software": None})
    plt.close(fig)


def _version(name: str, removed, predictions: pd.DataFrame, base: dict) -> dict:
    """Una variante de la acción frente al modelo congelado en los mismos folds (sección 11)."""
    errors = ev.fit_errors(predictions)
    check = ev.action_check(base["validation_rmse_by_fold"], errors["validation_rmse_by_fold"],
                            min_wins=ACTION_MIN_WINS, signature_moved=bool(errors["g"] < base["g"]))
    return {"version": name, "removed": removed, **errors, "signature": "la brecha G baja (overfitting)",
            "g_base": base["g"], "g_drops": bool(errors["g"] < base["g"]), "check": check}


def _action_test(X: pd.DataFrame, y: pd.Series, folds: list, predictions: pd.DataFrame, importance: pd.DataFrame,
                 harmful: tuple[str, ...], action: str, e_val: float, e_tr: float) -> dict:
    """Prueba de la acción del mapeo (quitar H), solo con train y sin tocar el modelo de producción:
    la versión de la sección 11 (H de los 5 folds) y la cruzada de la aclaración 13.3 (H_k de los otros
    cuatro folds, en al menos 3). Decide la cruzada."""
    if action != "drop_harmful_features":
        raise SystemExit(f"la fila del mapeo es {action!r}: este script solo prueba «quitar H»")
    base = ev.fit_errors(predictions)
    if not (math.isclose(base["e_val"], e_val, rel_tol=GUARD_RTOL)
            and math.isclose(base["e_tr"], e_tr, rel_tol=GUARD_RTOL)):
        raise SystemExit("fit_errors no reproduce E_val y E_tr de la validación cruzada: PARA")
    _, section_11 = ev.cross_validate_without(frozen_model, X, y, folds, {fold.number: harmful for fold in folds})
    cross_h = ev.cross_harmful_features(importance)
    _, cross = ev.cross_validate_without(frozen_model, X, y, folds, cross_h)
    section_11_result = _version("sección 11 (H de los 5 folds; circular: H se eligió mirando esos mismos bloques)",
                                 list(harmful), section_11, base)
    cross_result = _version(f"cruzada (H_k: importancia negativa en ≥ {ev.CROSS_MIN_FOLDS} de los otros 4 folds)",
                            {str(fold): list(features) for fold, features in cross_h.items()}, cross, base)
    accepted = cross_result["check"]["accepted"]
    return {
        "action": action,
        "decided_by": "sección 11 y aclaración 13.3 (el usuario, después de ver los resultados); decide la versión "
                      "cruzada",
        "date": DECISION_DATE,
        "base": {"e_val": base["e_val"], "e_tr": base["e_tr"], "g": base["g"],
                 "validation_rmse_by_fold": base["validation_rmse_by_fold"]},
        "section_11": section_11_result,
        "cross": cross_result,
        "accepted": accepted,
        "verdict": "la acción mejora el ajuste" if accepted else "la acción medida no mejora el ajuste",
        "applied_to_production": False,
        "limitations": [
            f"{ACTION_MIN_WINS} de {len(folds)} folds es una prueba débil (p ≈ 0,19 unilateral con una prueba del "
            "signo).",
            "H_k de un fold temprano sale de la importancia medida en los bloques de folds posteriores, cuyos modelos "
            "entrenaron con el bloque de validación de k: ese bloque no puntúa la selección, pero no es «solo pasado».",
        ],
    }


def main() -> int:
    summary = json.loads(TRAINING_SUMMARY.read_text(encoding="utf-8"))
    train, _ = sf.split_train_test(sf.load_sales(DATASET))  # el test se descarta aquí
    revenue = train["revenue_usd"].copy()
    del train
    X, y = ev.training_rows(revenue)
    folds = ev.calendar_folds(X.index)
    guards = _guards(summary, X, y, revenue, folds)
    print(f"Guardas: hiperparámetros congelados; último mes usado {revenue.index[-1]:%Y-%m}; folds 2–5 = "
          f"training_summary.json (máx. |dif.| {guards['folds_2_5_max_abs_difference']:.1e}); "
          f"Dummy 2–5 {guards['dummy_folds_2_5_pooled_rmse_z']:.5f}")

    # 1. Validación cruzada y referencias.
    models, predictions = ev.cross_validate(frozen_model, X, y, folds)
    model_metrics = _with_ratios(ev.fold_metrics(predictions, revenue))
    _, dummy_predictions = ev.cross_validate(DummyRegressor, X, y, folds)
    dummy_metrics = _with_ratios(ev.fold_metrics(dummy_predictions, revenue))
    _, persistence_predictions = ev.cross_validate(ev.LagPersistence, X, y, folds)
    persistence_metrics = _with_ratios(ev.fold_metrics(persistence_predictions, revenue))

    # 2. Suelo de ruido.
    floor = ev.noise_floor(revenue)
    control = ev.briefing_uniform_control()

    # 3. Curva de aprendizaje.
    windows = ev.learning_curve_windows(folds, ev.PANEL_SIZES + ev.EXTENSION_SIZES, X.index)
    curve = ev.learning_curve(frozen_model, X, y, windows)
    panel = ev.learning_curve_summary(curve[curve["size"].isin(ev.PANEL_SIZES)], ev.PANEL_FOLDS)
    extension = ev.learning_curve_summary(curve[curve["size"].isin(ev.EXTENSION_SIZES)])
    all_folds = ev.learning_curve_summary(curve)
    small, large = (panel.set_index("size").loc[size] for size in ev.CURVE_COMPARED_SIZES)
    curve_delta, curve_sd = float(large["mean_val"] - small["mean_val"]), float(large["sd_val"])

    # 4. Diagnóstico.
    val = model_metrics[model_metrics["role"] == "validation"].sort_values("fold")
    tr = model_metrics[model_metrics["role"] == "train"].sort_values("fold")
    dummy_val = dummy_metrics[dummy_metrics["role"] == "validation"].sort_values("fold")
    e_val = ev.pooled_rmse(val["rmse_z"])
    e_tr = float(tr["rmse_z"].mean())
    dummy = ev.pooled_rmse(dummy_val["rmse_z"])
    diagnosis = ev.diagnose(e_val=e_val, e_tr=e_tr, dummy=dummy, f_low=floor["f_low"], f_high=floor["f_high"],
                            curve_delta=curve_delta, curve_sd=curve_sd)
    lag24_sigma = floor["sigma_lag24"]
    diagnosis_with_lag24_floor = ev.diagnose(e_val=e_val, e_tr=e_tr, dummy=dummy, f_low=lag24_sigma,
                                             f_high=math.sqrt(2) * lag24_sigma,
                                             curve_delta=curve_delta, curve_sd=curve_sd)
    # Medidas de los residuos (sección 10) y fila del mapeo, sin probar la acción.
    lag24 = ev.lag24_correlation(predictions, sf.yoy_log_ratio(revenue))
    importance = ev.validation_permutation_importance(models, X, y, folds)
    harmful = ev.harmful_features(importance)
    action = ev.corrective_action(diagnosis["label"], lag24_signal=lag24["signal"], harmful=harmful)

    per_fold = []
    for v, t, d in zip(val.itertuples(), tr.itertuples(), dummy_val.itertuples(), strict=True):
        result = ev.diagnose(e_val=v.rmse_z, e_tr=t.rmse_z, dummy=d.rmse_z, f_low=floor["f_low"],
                             f_high=floor["f_high"], curve_delta=curve_delta, curve_sd=curve_sd)
        # Decisión posterior 2: números y regla cumplida, sin etiqueta forzada (la regla 4 necesita una
        # curva que no existe por fold).
        entry = {"fold": int(v.fold), "validation_year": v.first_month.year, "e_val": v.rmse_z,
                 "e_tr": t.rmse_z, "dummy": d.rmse_z, "g": result["g"], "s": result["s"],
                 "rule": result["rule"], "label": None, "e_tr_below_f_low": bool(t.rmse_z < floor["f_low"])}
        if int(v.fold) == 1:
            entry["note"] = (f"S < {ev.MIN_SKILL} convive con E_tr = {t.rmse_z:.4f}, muy por debajo de F_low = "
                             f"{floor['f_low']:.4f}: con 12 filas, memoriza y no generaliza.")
        per_fold.append(entry)

    # Decisión posterior 1 (usuario, después de ver los números): la etiqueta global.
    val_25 = val[val["fold"] >= 2]
    tr_25 = tr[tr["fold"] >= 2]
    e_val_25 = ev.pooled_rmse(val_25["rmse_z"])
    e_tr_25 = float(tr_25["rmse_z"].mean())
    dummy_25 = ev.pooled_rmse(dummy_val[dummy_val["fold"] >= 2]["rmse_z"])
    panel_by_size = panel.set_index("size")
    final_label = {
        "label": FINAL_LABEL,
        "decided_by": "el usuario, después de ver los resultados (evaluation_report.md, «Aclaraciones posteriores "
                      "a los resultados»); las secciones 9 y 10 no se cambian",
        "date": DECISION_DATE,
        "rule_4_not_applied": "la regla 4 («curva plana → underfitting») contradice la definición del ticket "
                              "(underfitting = falla incluso en train), y aquí E_tr está por debajo de F_low",
        "borderline": "entre bien ajustado y overfitting leve",
        "evidence": {
            "rule_2_met_by_pct": 100 * (e_val / diagnosis["floor_limit"] - 1),
            "e_val_folds_1_5": e_val, "e_val_folds_2_5": e_val_25, "floor_limit": diagnosis["floor_limit"],
            "e_val_folds_2_5_below_limit": bool(e_val_25 <= diagnosis["floor_limit"]),
            "depends_on_fold_1_train_rows": len(folds[0].train),
            "e_tr_folds_1_5": e_tr, "e_tr_folds_2_5": e_tr_25, "f_low": floor["f_low"],
            "e_tr_below_f_low": bool(e_tr < floor["f_low"] and e_tr_25 < floor["f_low"]),
            "g_folds_1_5": e_val / e_tr, "g_folds_2_5": e_val_25 / e_tr_25,
            "g_expected_range_without_overfit": list(G_EXPECTED_RANGE),
            "s_folds_1_5": diagnosis["s"], "s_folds_2_5": 1 - e_val_25 / dummy_25,
            "harmful_features": list(harmful),
            "rule_2_curve_confirmation_met": diagnosis["curve_confirms"],  # la regla 2 la pedía
            "curve_trend": diagnosis["curve_trend"],
            "curve_validation_30_36": [float(panel_by_size.loc[30, "mean_val"]),
                                       float(panel_by_size.loc[36, "mean_val"])],
            "curve_train_30_36": [float(panel_by_size.loc[30, "mean_train"]),
                                  float(panel_by_size.loc[36, "mean_train"])],
            "curve_reading": "curva plana con brecha persistente: más datos no lo corrigen en este rango; no indica sesgo",
        },
    }

    # 5. Estabilidad.
    stability = _stability(model_metrics, dummy_metrics, persistence_metrics, predictions, revenue, panel)
    stability["seeds"] = _seeds(X, y, revenue, folds)

    # 6. Prueba de la acción (sección 11 y aclaración 13.3), sin aplicarla al modelo de producción.
    action_test = _action_test(X, y, folds, predictions, importance, harmful, action, e_val, e_tr)

    result = {
        "description": "Diagnóstico del ajuste del modelo de predicción de ventas (solo train, predicción de un paso). "
                       "Criterios en data/eval/evaluation_report.md; valores sin redondear.",
        "model_commit": FROZEN_COMMIT,
        "guards": guards,
        "folds": [{"fold": fold.number, "train_rows": len(fold.train), "train_first": fold.train[0],
                   "train_last": fold.train[-1], "validation_first": fold.validation[0],
                   "validation_last": fold.validation[-1]} for fold in folds],
        "cross_validation": {
            "model_by_fold": _records(model_metrics),
            "model_validation": _aggregates(model_metrics, "validation"),
            "model_train": _aggregates(model_metrics, "train"),
            "dummy_by_fold": _records(dummy_metrics),
            "dummy_validation": _aggregates(dummy_metrics, "validation"),
            "persistence_by_fold": _records(persistence_metrics),
            "persistence_validation": _aggregates(persistence_metrics, "validation"),
        },
        "noise_floor": {key: value for key, value in floor.items()} | {
            "briefing_uniform_control_assumption": control,
        },
        "final_label": final_label,
        "diagnosis": diagnosis | {"curve_compared_sizes": list(ev.CURVE_COMPARED_SIZES),
                                  "panel_folds": list(ev.PANEL_FOLDS),
                                  "note": "resultado literal de las reglas de la sección 9; la etiqueta final está en "
                                          "final_label"},
        "diagnosis_with_lag24_floor": diagnosis_with_lag24_floor,
        "diagnosis_by_fold": per_fold,
        "learning_curve": {
            "panel_sizes": list(ev.PANEL_SIZES), "panel_folds": list(ev.PANEL_FOLDS),
            "extension_sizes": list(ev.EXTENSION_SIZES),
            "by_window": _records(curve),
            "panel": _records(panel),
            "extension": _records(extension),
            "all_available_folds": _records(all_folds),
        },
        "stability": stability,
        "residual_measures": {
            "lag24_correlation": lag24,
            "permutation_importance_validation": {
                "by_fold": {str(fold): {feature: float(value) for feature, value in row.items()}
                            for fold, row in importance.iterrows()},
                "mean_over_folds": {feature: float(value) for feature, value in importance.mean().items()},
                "negative_folds": {feature: int(value) for feature, value in (importance < 0).sum().items()},
                "n_repeats": ev.PERMUTATION_REPEATS, "random_state": ev.RANDOM_STATE,
                "harmful_features": list(harmful), "min_folds": ev.MIN_AGREEING_FOLDS,
            },
        },
        "corrective_action_row": {"label": diagnosis["label"], "final_label": FINAL_LABEL,
                                  "lag24_signal": lag24["signal"],
                                  "harmful_features": list(harmful), "action": action, "tested": True,
                                  "accepted": action_test["accepted"]},
        "action_test": action_test,
    }
    DIAGNOSIS.write_text(json.dumps(_clean(result), indent=2, ensure_ascii=False, allow_nan=False) + "\n",
                         encoding="utf-8", newline="\n")
    _plot(panel, extension, floor, dummy, e_val)

    print(f"E_val {e_val:.4f} · E_tr {e_tr:.4f} · G {diagnosis['g']:.3f} · D {dummy:.4f} · S {diagnosis['s']:.3f} · "
          f"F [{floor['f_low']:.4f}, {floor['f_high']:.4f}] · regla {diagnosis['rule']} → {diagnosis['label']} · "
          f"etiqueta final (decisión posterior): {FINAL_LABEL}")
    print(f"(a) r = {lag24['pooled_r']:+.3f} (umbral {lag24['threshold']:.3f}, mismo signo en "
          f"{lag24['same_sign_folds']} folds) → señal {lag24['signal']} · (b) dañinas {list(harmful)} · "
          f"acción de la tabla: {action}")
    for key in ("section_11", "cross"):
        version, check = action_test[key], action_test[key]["check"]
        print(f"Acción {key}: E_val {version['e_val']:.4f} · G {version['g']:.3f} (base {version['g_base']:.3f}) · "
              f"gana {check['wins']}/{check['folds']} · mejora media {check['mean_gain']:+.5f} (EE {check['se']:.5f}) "
              f"→ aceptada {check['accepted']}")
    print(f"Veredicto (versión cruzada): {action_test['verdict']}")
    print(f"Escrito: {DIAGNOSIS.relative_to(ROOT).as_posix()} y {FIGURE.relative_to(ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # la consola de Windows (cp1252) rompe las tildes
    sys.exit(main())
