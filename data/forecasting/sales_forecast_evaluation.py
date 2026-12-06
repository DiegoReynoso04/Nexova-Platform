"""Evaluación técnica del modelo de predicción de ventas: validación cruzada temporal de un paso,
curva de aprendizaje, suelo de ruido, referencias, medidas de los residuos y reglas de diagnóstico.

Método y criterios: `data/eval/evaluation_report.md` (escritos antes de calcular nada). Lo usa
`scripts/diagnose_sales_forecast.py` (capa fina) y lo prueba
`tests/pipelines/test_sales_forecast_evaluation.py`. Entorno: el `pyproject.toml` de la raíz.

- **El modelo llega como parámetro:** `make_model` es una función sin argumentos que devuelve un
  modelo sin ajustar (con `fit` y `predict`), como en `sales_forecasting.backtest_residuals`. Este
  módulo no importa nada de `scripts/` ni cambia nada del modelo congelado en el commit 43647cf.
- **Solo train:** todas las funciones que reciben ingresos rechazan meses posteriores a 2023-12.
- **Folds por calendario:** `TimeSeriesSplit(n_splits=5, test_size=12, gap=0)` sobre las 72 filas,
  convertido a meses. Las filas se seleccionan por mes, así que un fold no se desplaza aunque falten
  filas posteriores (p. ej. al corromper la validación en los tests).
- Sin E/S y sin imprimir nada.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, RegressorMixin
from sklearn.inspection import permutation_importance
from sklearn.model_selection import TimeSeriesSplit

import sales_forecasting as sf

# --- Diseño (sección 3 y 7 del reporte) ----------------------------------------------------------

N_SPLITS = 5
TEST_SIZE = 12
GAP = 0
PANEL_SIZES = (12, 18, 24, 30, 36)
PANEL_FOLDS = (3, 4, 5)  # bloques de validación 2021, 2022 y 2023
EXTENSION_SIZES = (48, 60)
CURVE_COMPARED_SIZES = (30, 36)  # la tendencia de la curva: de 30 a 36 meses, en el panel principal

# --- Criterios (sección 9) -----------------------------------------------------------------------

MIN_SKILL = 0.10  # S = 1 − E_val / D
FLOOR_MARGIN = 1.2  # E_val frente a 1,2 · F_high
GAP_SMALL = 1.2  # G = E_val / E_tr
GAP_LARGE = 1.5
MEMORIZATION = 0.8  # E_tr frente a 0,8 · F_low
ESTIMATOR_TOLERANCE = 0.17  # dos errores estándar relativos de σ̂_e (sección 6)

# --- Medidas de los residuos (sección 10) ---------------------------------------------------------

MIN_AGREEING_FOLDS = 4
PERMUTATION_REPEATS = 30
RANDOM_STATE = 42
# Versión cruzada de la prueba de la acción (reporte, aclaración 13.3, posterior a los resultados):
# H_k sale de los otros cuatro folds, con importancia negativa en al menos tres.
CROSS_MIN_FOLDS = 3

LABELS = ("underfitting", "overfitting", "bien ajustado")
ACTIONS = ("drop_harmful_features", "min_samples_leaf_4", "add_z_lag_24", "max_depth_3", "none")

# Control con el briefing (§4), solo como suposición: «±5 %» alrededor de la tendencia, caída de
# agosto del 15–25 % y alza de enero–febrero del 15–20 %, como factores uniformes.
BRIEFING_FACTORS = {"rest": (0.95, 1.05), "august": (0.75, 0.85), "jan_feb": (1.15, 1.20)}
MONTHS_PER_GROUP = {"rest": 9, "august": 1, "jan_feb": 2}

MakeModel = Callable[[], object]


@dataclass(frozen=True)
class Fold:
    """Un fold: `number` desde 1, y los meses de train y de validación (en orden)."""

    number: int
    train: pd.DatetimeIndex
    validation: pd.DatetimeIndex


@dataclass(frozen=True)
class LearningWindow:
    """Un punto de la curva: `size` meses de train inmediatamente anteriores a la validación del fold."""

    size: int
    fold: int
    train: pd.DatetimeIndex
    validation: pd.DatetimeIndex


def _require_monthly_index(index: pd.Index) -> None:
    if (not isinstance(index, pd.DatetimeIndex) or index.empty
            or not index.equals(pd.date_range(index[0], index[-1], freq="MS"))):
        raise sf.SalesDataError("hace falta un índice mensual consecutivo y ordenado (inicio de mes)")


def _require_training_months(revenue: pd.Series) -> None:
    _require_monthly_index(revenue.index)
    if revenue.index[-1] > sf.TRAIN_END:
        raise sf.SalesDataError(f"la evaluación solo usa train: la serie llega a {revenue.index[-1]:%Y-%m} "
                                f"(máximo {sf.TRAIN_END:%Y-%m})")


# --- Filas y folds ------------------------------------------------------------------------------


def training_rows(revenue: pd.Series) -> tuple[pd.DataFrame, pd.Series]:
    """Features y target (`z`) de la serie de train, solo las filas completas: las de
    `sales_forecasting.supervised_rows`, con la garantía de que la serie no pasa de 2023-12."""
    _require_training_months(revenue)
    return sf.supervised_rows(revenue)


def calendar_folds(index: pd.DatetimeIndex, n_splits: int = N_SPLITS, test_size: int = TEST_SIZE,
                   gap: int = GAP) -> list[Fold]:
    """`TimeSeriesSplit(n_splits, test_size, gap)` sobre las filas de `index`, en orden y sin barajar,
    convertido a meses: train expansivo desde la primera fila y validación en bloques consecutivos."""
    _require_monthly_index(index)
    splitter = TimeSeriesSplit(n_splits=n_splits, test_size=test_size, gap=gap)
    return [Fold(number, index[train], index[validation])
            for number, (train, validation) in enumerate(splitter.split(np.arange(len(index))), start=1)]


def fit_fold(make_model: MakeModel, X: pd.DataFrame, y: pd.Series, fold: Fold):
    """Un modelo nuevo ajustado solo con las filas de train del fold (seleccionadas por mes). Si el
    modelo es un `Pipeline` con escalado, el scaler se ajusta aquí, con esas filas y ninguna más."""
    return make_model().fit(X.loc[fold.train], y.loc[fold.train])


def cross_validate(make_model: MakeModel, X: pd.DataFrame, y: pd.Series,
                   folds: Sequence[Fold]) -> tuple[list, pd.DataFrame]:
    """Ajusta un modelo por fold y predice `z` de un paso en sus filas de train (dentro de muestra) y
    de validación. Devuelve los modelos y una tabla `fold, role, month, z, z_hat`."""
    models, parts = [], []
    for fold in folds:
        model = fit_fold(make_model, X, y, fold)
        models.append(model)
        for role, months in (("train", fold.train), ("validation", fold.validation)):
            parts.append(pd.DataFrame({
                "fold": fold.number,
                "role": role,
                "month": months,
                "z": y.loc[months].to_numpy(dtype=float),
                "z_hat": np.asarray(model.predict(X.loc[months]), dtype=float),
            }))
    return models, pd.concat(parts, ignore_index=True)


# --- Métricas -----------------------------------------------------------------------------------


def one_step_usd(z_hat: pd.Series, revenue: pd.Series) -> pd.Series:
    """`ŷ_t = y_{t-12} · exp(ẑ_t)` con `y_{t-12}` **real** (predicción de un paso en USD)."""
    base = revenue.shift(12).loc[z_hat.index]
    return (base * np.exp(z_hat)).rename("forecast_usd")


def fold_metrics(predictions: pd.DataFrame, revenue: pd.Series) -> pd.DataFrame:
    """Por fold y por papel (train o validación): RMSE, MAE y sesgo (`ẑ − z`) de `z`, y RMSE, MAE y
    sesgo de la predicción de un paso en USD, también en % del ingreso medio real de esas filas."""
    records = []
    for (fold, role), rows in predictions.groupby(["fold", "role"], sort=True):
        months = pd.DatetimeIndex(rows["month"])
        z_error = rows["z_hat"].to_numpy() - rows["z"].to_numpy()
        actual = revenue.loc[months].to_numpy(dtype=float)
        forecast = one_step_usd(pd.Series(rows["z_hat"].to_numpy(), index=months), revenue).to_numpy()
        usd_error = forecast - actual
        mean = float(actual.mean())
        records.append({
            "fold": fold,
            "role": role,
            "n": len(rows),
            "first_month": months.min(),
            "last_month": months.max(),
            "rmse_z": float(np.sqrt(np.mean(z_error ** 2))),
            "mae_z": float(np.mean(np.abs(z_error))),
            "bias_z": float(np.mean(z_error)),
            "rmse_usd": float(np.sqrt(np.mean(usd_error ** 2))),
            "mae_usd": float(np.mean(np.abs(usd_error))),
            "bias_usd": float(np.mean(usd_error)),
            "mean_revenue_usd": mean,
            "rmse_pct_of_mean": 100 * float(np.sqrt(np.mean(usd_error ** 2))) / mean,
            "mae_pct_of_mean": 100 * float(np.mean(np.abs(usd_error))) / mean,
            "bias_pct_of_mean": 100 * float(np.mean(usd_error)) / mean,
        })
    return pd.DataFrame.from_records(records)


def pooled_rmse(fold_rmse: Sequence[float]) -> float:
    """Raíz del MSE medio de los folds (como `GridSearchCV` con `neg_mean_squared_error`)."""
    return float(np.sqrt(np.mean(np.square(np.asarray(fold_rmse, dtype=float)))))


def fold_summary(values: Sequence[float]) -> dict[str, float]:
    """Media, desviación (ddof = 1), coeficiente de variación, mínimo, máximo y número de folds."""
    array = np.asarray(values, dtype=float)
    mean = float(array.mean())
    sd = float(array.std(ddof=1)) if array.size > 1 else float("nan")
    return {"mean": mean, "sd": sd, "cv": sd / mean, "min": float(array.min()), "max": float(array.max()),
            "n": int(array.size)}


class LagPersistence(RegressorMixin, BaseEstimator):
    """Referencia de persistencia: `ẑ_t = z_{t-1}` (la feature `z_lag_1`). `fit` no aprende nada. Es un
    estimador de scikit-learn para que `permutation_importance` lo acepte."""

    def fit(self, X: pd.DataFrame, y: pd.Series | None = None) -> LagPersistence:
        return self

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        return np.asarray(X["z_lag_1"], dtype=float)


def with_z_lag_24(X: pd.DataFrame, y: pd.Series, revenue: pd.Series) -> tuple[pd.DataFrame, pd.Series]:
    """Las features más `z_lag_24 = z_{t-24}` (causal: lee `y_{t-24}` e `y_{t-36}`), solo en las filas
    donde existe. Con la serie de train cuesta 12 filas: 2019-01..2023-12. No toca el modelo congelado."""
    _require_training_months(revenue)
    lag = sf.yoy_log_ratio(revenue).shift(24).rename("z_lag_24")
    extended = X.join(lag)
    complete = extended["z_lag_24"].notna()
    return extended.loc[complete], y.loc[complete[complete].index]


# --- Curva de aprendizaje -----------------------------------------------------------------------


def learning_curve_windows(folds: Sequence[Fold], sizes: Sequence[int],
                           available: pd.DatetimeIndex) -> list[LearningWindow]:
    """Para cada tamaño y cada fold, los `size` meses **inmediatamente anteriores** al bloque de
    validación (no los más antiguos, como `sklearn.learning_curve`). Un tamaño se omite en un fold
    si esos meses no están todos en `available` (las filas de train)."""
    windows = []
    for size in sizes:
        for fold in folds:
            last = fold.validation[0] - pd.DateOffset(months=1)
            train = pd.date_range(end=last, periods=size, freq="MS")
            if train.isin(available).all() and train.isin(fold.train).all():
                windows.append(LearningWindow(size, fold.number, train, fold.validation))
    return windows


def learning_curve(make_model: MakeModel, X: pd.DataFrame, y: pd.Series,
                   windows: Sequence[LearningWindow]) -> pd.DataFrame:
    """RMSE de `z` dentro de muestra (en la ventana) y en la validación, por ventana."""
    records = []
    for window in windows:
        model = make_model().fit(X.loc[window.train], y.loc[window.train])
        train_error = np.asarray(model.predict(X.loc[window.train]), dtype=float) - y.loc[window.train].to_numpy()
        val_error = np.asarray(model.predict(X.loc[window.validation]), dtype=float) - y.loc[window.validation].to_numpy()
        records.append({"size": window.size, "fold": window.fold,
                        "rmse_train": float(np.sqrt(np.mean(train_error ** 2))),
                        "rmse_val": float(np.sqrt(np.mean(val_error ** 2)))})
    return pd.DataFrame.from_records(records, columns=["size", "fold", "rmse_train", "rmse_val"])


def learning_curve_summary(curve: pd.DataFrame, folds: Sequence[int] | None = None) -> pd.DataFrame:
    """Media y desviación (ddof = 1) entre folds por tamaño, con el número de folds; solo los folds
    indicados (el panel principal usa `PANEL_FOLDS`)."""
    rows = curve if folds is None else curve[curve["fold"].isin(folds)]
    grouped = rows.groupby("size", sort=True)
    return pd.DataFrame({
        "n_folds": grouped["fold"].count(),
        "mean_train": grouped["rmse_train"].mean(),
        "sd_train": grouped["rmse_train"].std(ddof=1),
        "mean_val": grouped["rmse_val"].mean(),
        "sd_val": grouped["rmse_val"].std(ddof=1),
    }).reset_index()


def curve_trend(delta: float, sd: float) -> str:
    """`dropping` si la validación baja más que la desviación entre folds, `flat` si el cambio es
    menor que esa desviación y `rising` si sube más que ella (`delta` = media mayor − media menor)."""
    if abs(delta) < sd:
        return "flat"
    return "dropping" if delta < 0 else "rising"


# --- Suelo de ruido (sección 6) -----------------------------------------------------------------

MONTH_GROUP = {month: ("august" if month == 8 else "jan_feb" if month in (1, 2) else "rest")
               for month in range(1, 13)}


def noise_sigma_regression(revenue: pd.Series) -> dict:
    """Estimador (i): `log y` por mínimos cuadrados con un efecto por año, una pendiente dentro de
    cada año y un efecto por mes; `σ̂_e = √(SSR / (n − rango))`. Las columnas de pendiente suman una
    función del mes, así que el rango es una menos que el número de columnas."""
    _require_monthly_index(revenue.index)
    log_y = np.log(revenue.to_numpy(dtype=float))
    years = revenue.index.year.to_numpy()
    months = revenue.index.month.to_numpy()
    year_values = np.unique(years)
    centered = months - 6.5
    columns = [(years == year).astype(float) for year in year_values]
    columns += [np.where(years == year, centered, 0.0) for year in year_values]
    columns += [(months == month).astype(float) for month in range(2, 13)]
    design = np.column_stack(columns)
    coefficients, _, rank, _ = np.linalg.lstsq(design, log_y, rcond=None)
    residuals = log_y - design @ coefficients
    dof = len(log_y) - int(rank)
    sigma = float(np.sqrt(np.sum(residuals ** 2) / dof))
    return {"sigma": sigma, "columns": design.shape[1], "rank": int(rank), "dof": dof,
            "residuals": pd.Series(residuals, index=revenue.index, name="residual_log")}


def noise_sigma_lag24(revenue: pd.Series) -> dict:
    """Estimador (ii): si el crecimiento alterna exactamente cada año, `z_t − z_{t-24}` solo lleva
    ruido (`e_t − e_{t-12} − e_{t-24} + e_{t-36}`) y `σ̂_e² = Var(z_t − z_{t-24}) / 4` (ddof = 1)."""
    _require_monthly_index(revenue.index)
    z = sf.yoy_log_ratio(revenue)
    difference = (z - z.shift(24)).dropna()
    return {"sigma": float(np.sqrt(difference.var(ddof=1) / 4)), "n": int(difference.size)}


def noise_floor(revenue: pd.Series) -> dict:
    """El suelo de la sección 6: `F_low = σ̂_e` y `F_high = √2 · σ̂_e` con el estimador (i), el (ii)
    como control y el RMS del residuo de (i) por grupo de meses (sin corregir por grados de libertad)."""
    regression = noise_sigma_regression(revenue)
    lag24 = noise_sigma_lag24(revenue)
    sigma = regression["sigma"]
    groups = regression["residuals"].groupby(regression["residuals"].index.month.map(MONTH_GROUP))
    relative = lag24["sigma"] / sigma - 1 if sigma > 0 else float("nan")
    return {
        "sigma_regression": sigma,
        "regression_rank": regression["rank"],
        "regression_dof": regression["dof"],
        "sigma_lag24": lag24["sigma"],
        "lag24_n": lag24["n"],
        "lag24_relative_difference": relative,
        "estimators_disagree": bool(abs(relative) > ESTIMATOR_TOLERANCE),
        "f_low": sigma,
        "f_high": math.sqrt(2) * sigma,
        "residual_rms_by_group": {group: float(np.sqrt(np.mean(values ** 2))) for group, values in groups},
    }


def log_uniform_variance(low: float, high: float) -> float:
    """`Var(log X)` con `X ~ U(low, high)`, en forma cerrada."""

    def first(x: float) -> float:  # ∫ log x dx
        return x * math.log(x) - x

    def second(x: float) -> float:  # ∫ log² x dx
        return x * (math.log(x) ** 2 - 2 * math.log(x) + 2)

    width = high - low
    mean = (first(high) - first(low)) / width
    return (second(high) - second(low)) / width - mean ** 2


def briefing_uniform_control() -> dict:
    """Control (iii), **suposición**: `σ_e` si los rangos del briefing (§4) fueran factores uniformes e
    independientes cada año, ponderado por el número de meses de cada grupo."""
    variances = {group: log_uniform_variance(*bounds) for group, bounds in BRIEFING_FACTORS.items()}
    pooled = sum(MONTHS_PER_GROUP[group] * variance for group, variance in variances.items()) / 12
    sigma = math.sqrt(pooled)
    return {"sigma_by_group": {group: math.sqrt(variance) for group, variance in variances.items()},
            "f_low": sigma, "f_high": math.sqrt(2) * sigma}


# --- Medidas de los residuos (sección 10) ---------------------------------------------------------


def lag24_correlation(predictions: pd.DataFrame, z: pd.Series, min_folds: int = MIN_AGREEING_FOLDS) -> dict:
    """Medida (a): correlación de Pearson entre el residuo de validación `z − ẑ` y `z_{t-24}`,
    conjunta y por fold. Hay señal si |r| conjunta ≥ 2/√n y tiene el mismo signo en al menos
    `min_folds` folds."""
    rows = predictions[predictions["role"] == "validation"]
    months = pd.DatetimeIndex(rows["month"])
    residual = rows["z"].to_numpy() - rows["z_hat"].to_numpy()
    lagged = z.shift(24).loc[months].to_numpy(dtype=float)
    if np.isnan(lagged).any():
        raise sf.SalesDataError("algún mes de validación no tiene z_{t-24}")
    pooled = float(np.corrcoef(residual, lagged)[0, 1])
    per_fold = {}
    for fold in sorted(rows["fold"].unique()):
        mask = (rows["fold"] == fold).to_numpy()
        per_fold[int(fold)] = float(np.corrcoef(residual[mask], lagged[mask])[0, 1])
    agreeing = sum(1 for value in per_fold.values() if np.sign(value) == np.sign(pooled))
    threshold = 2 / math.sqrt(residual.size)
    return {"pooled_r": pooled, "n": int(residual.size), "threshold": threshold, "per_fold_r": per_fold,
            "same_sign_folds": agreeing, "min_folds": min_folds,
            "signal": bool(abs(pooled) >= threshold and agreeing >= min_folds)}


def validation_permutation_importance(models: Sequence, X: pd.DataFrame, y: pd.Series, folds: Sequence[Fold],
                                      n_repeats: int = PERMUTATION_REPEATS,
                                      random_state: int = RANDOM_STATE) -> pd.DataFrame:
    """Medida (b): por fold, aumento medio del MSE de `z` del bloque de validación al permutar cada
    feature (`permutation_importance`, `n_jobs=1`). Filas: folds; columnas: features."""
    rows = {}
    for model, fold in zip(models, folds, strict=True):
        result = permutation_importance(model, X.loc[fold.validation], y.loc[fold.validation],
                                        scoring="neg_mean_squared_error", n_repeats=n_repeats,
                                        random_state=random_state, n_jobs=1)
        rows[fold.number] = result.importances_mean
    return pd.DataFrame.from_dict(rows, orient="index", columns=list(X.columns))


def harmful_features(importance: pd.DataFrame, min_folds: int = MIN_AGREEING_FOLDS) -> tuple[str, ...]:
    """Las features con importancia media **negativa** (permutarlas mejora la validación) en al menos
    `min_folds` folds. Una importancia de 0 (la feature no se usa) no cuenta."""
    negative = (importance < 0).sum(axis=0)
    return tuple(feature for feature in importance.columns if negative[feature] >= min_folds)


def cross_harmful_features(importance: pd.DataFrame,
                           min_folds: int = CROSS_MIN_FOLDS) -> dict[int, tuple[str, ...]]:
    """H_k para cada fold k: las features con importancia negativa en al menos `min_folds` de los
    **otros** folds. La importancia medida en el bloque de validación de k no interviene en H_k, así
    que la selección no se puntúa con el mismo bloque con el que después se mide."""
    return {int(fold): harmful_features(importance.drop(index=fold), min_folds) for fold in importance.index}


def cross_validate_without(make_model: MakeModel, X: pd.DataFrame, y: pd.Series, folds: Sequence[Fold],
                           dropped: Mapping[int, Sequence[str]]) -> tuple[list, pd.DataFrame]:
    """Como `cross_validate`, pero el modelo del fold k se ajusta y predice sin las columnas
    `dropped[k]` (un conjunto por fold). Con conjuntos vacíos da exactamente `cross_validate`."""
    missing = [fold.number for fold in folds if fold.number not in dropped]
    if missing:
        raise ValueError(f"folds sin columnas a quitar: {missing}")
    models, parts = [], []
    for fold in folds:
        removed = list(dropped[fold.number])
        unknown = sorted(set(removed) - set(X.columns))
        if unknown:
            raise ValueError(f"columnas desconocidas en el fold {fold.number}: {unknown}")
        if len(set(removed)) == X.shape[1]:
            raise ValueError(f"el fold {fold.number} se quedaría sin ninguna feature")
        fold_models, predictions = cross_validate(make_model, X.drop(columns=removed), y, [fold])
        models += fold_models
        parts.append(predictions)
    return models, pd.concat(parts, ignore_index=True)


def fit_errors(predictions: pd.DataFrame) -> dict:
    """E_val, E_tr y G de la sección 9 a partir de la tabla de `cross_validate`: E_val es la raíz del
    MSE medio de los bloques de validación y E_tr, la media del RMSE de train de cada fold."""
    error = predictions["z_hat"] - predictions["z"]
    rmse = (error ** 2).groupby([predictions["role"], predictions["fold"]]).mean() ** 0.5
    validation = rmse.loc["validation"].sort_index()
    e_val = pooled_rmse(validation.to_numpy())
    e_tr = float(rmse.loc["train"].mean())
    return {"e_val": e_val, "e_tr": e_tr, "g": e_val / e_tr,
            "validation_rmse_by_fold": validation.to_numpy(dtype=float).tolist()}


# --- Diagnóstico y acción (secciones 9–11) --------------------------------------------------------


def _shortfall(value: float, op: str, threshold: float) -> float:
    """Cuánto le falta a `value op threshold` para cumplirse, relativo al umbral (0 si se cumple)."""
    if op == "<":
        gap = value - threshold
    else:  # ">" o ">="
        gap = threshold - value
    return max(0.0, gap / abs(threshold))


def diagnose(*, e_val: float, e_tr: float, dummy: float, f_low: float, f_high: float,
             curve_delta: float, curve_sd: float) -> dict:
    """Las reglas de la sección 9, en orden; la primera que se cumple da la etiqueta. En la zona
    intermedia decide la curva (`curve_delta` = media de validación en 36 − en 30 meses del panel
    principal; `curve_sd` = desviación entre folds en 36): si baja, overfitting; si se aplana,
    underfitting; si sube, la regla cuyo umbral queda más cerca de cumplirse."""
    g = e_val / e_tr
    s = 1 - e_val / dummy
    floor = FLOOR_MARGIN * f_high
    trend = curve_trend(curve_delta, curve_sd)
    rule1 = s < MIN_SKILL or (e_val > floor and g < GAP_SMALL)
    rule2 = e_val > floor and (g >= GAP_LARGE or e_tr < MEMORIZATION * f_low)
    rule3 = e_val <= floor and s >= MIN_SKILL and g < GAP_LARGE

    margins = {
        1: min(_shortfall(s, "<", MIN_SKILL),
               max(_shortfall(e_val, ">", floor), _shortfall(g, "<", GAP_SMALL))),
        2: max(_shortfall(e_val, ">", floor),
               min(_shortfall(g, ">=", GAP_LARGE), _shortfall(e_tr, "<", MEMORIZATION * f_low))),
        3: max(_shortfall(e_val, "<", floor), _shortfall(s, ">=", MIN_SKILL), _shortfall(g, "<", GAP_LARGE)),
    }
    nearest = min(margins, key=lambda rule: (margins[rule], rule))

    if rule1:
        label, rule = "underfitting", 1
    elif rule2:
        label, rule = "overfitting", 2
    elif rule3:
        label, rule = "bien ajustado", 3
    else:
        rule = 4
        if trend == "dropping":
            label = "overfitting"
        elif trend == "flat":
            label = "underfitting"
        else:
            label = LABELS[nearest - 1]
    return {
        "label": label, "rule": rule, "g": g, "s": s, "e_val": e_val, "e_tr": e_tr, "dummy": dummy,
        "f_low": f_low, "f_high": f_high, "floor_limit": floor,
        "curve_delta": curve_delta, "curve_sd": curve_sd, "curve_trend": trend,
        "curve_confirms": (trend == "flat" and e_val > floor) if label == "underfitting"
        else (trend == "dropping") if label == "overfitting" else None,
        "memorizes_noise": label == "bien ajustado" and e_tr < f_low,
        "rule_margins": margins, "nearest_rule": nearest,
    }


def corrective_action(label: str, *, lag24_signal: bool, harmful: Sequence[str]) -> str:
    """La tabla de la sección 10: una acción por etiqueta y patrón medido."""
    if label == "overfitting":
        return "drop_harmful_features" if harmful else "min_samples_leaf_4"
    if label == "underfitting":
        return "add_z_lag_24" if lag24_signal else "max_depth_3"
    if label == "bien ajustado":
        if lag24_signal:
            return "add_z_lag_24"
        return "drop_harmful_features" if harmful else "none"
    raise ValueError(f"etiqueta desconocida: {label}")


def action_check(base_rmse: Sequence[float], variant_rmse: Sequence[float], *, min_wins: int,
                 signature_moved: bool) -> dict:
    """Sección 11: la variante se acepta si baja el RMSE de validación en al menos `min_wins` folds,
    la mejora media por parejas supera su error estándar y la firma del diagnóstico se mueve como se
    espera."""
    base = np.asarray(base_rmse, dtype=float)
    variant = np.asarray(variant_rmse, dtype=float)
    if base.shape != variant.shape or base.size < 2:
        raise ValueError("hacen falta dos listas del mismo tamaño, con al menos dos folds")
    gains = base - variant
    wins = int(np.sum(gains > 0))
    mean_gain = float(gains.mean())
    se = float(gains.std(ddof=1) / math.sqrt(gains.size))
    return {"wins": wins, "folds": int(gains.size), "min_wins": min_wins, "gains": gains.tolist(),
            "mean_gain": mean_gain, "se": se, "signature_moved": signature_moved,
            "accepted": bool(wins >= min_wins and mean_gain > se and signature_moved)}
