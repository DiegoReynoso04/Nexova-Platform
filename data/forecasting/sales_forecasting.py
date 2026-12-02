"""Modelo de predicción de ventas de Nexova: carga, validación, split 8/2 años, features causales,
predicción recursiva, backtest y banda, referencias y métricas.

Briefing: `docs/sales-forecasting/briefing.md` (§2, §4 y §5). Lo usa `scripts/train_sales_forecast.py`
y `scripts/evaluate_sales_forecast.py` (capas finas) y lo prueba
`tests/pipelines/test_sales_forecast.py`. Sin E/S salvo `load_sales`, que
solo lee el CSV. Entorno: el `pyproject.toml` de la raíz (pandas, numpy, scikit-learn).

Decisiones que fija este módulo (detalle en `data/forecasting/README.es.md`):

- **Nulos:** nunca se imputan ni se borran filas. `handle_missing` aplica la política por columna
  (`MISSING_POLICY`): un nulo en `month`, `business_line` o `revenue_usd` (el target; el briefing
  §5 exige los 120 meses) hace fallar la carga; en `active_contracts` y `avg_contract_value_usd`,
  que no son features, se informa del recuento y se sigue.
- **Fuga:** `revenue_usd ≈ active_contracts × avg_contract_value_usd` en el mismo mes (error
  relativo máximo del 0,30 % en el dataset), y en una predicción a 24 meses esas dos columnas no se
  conocen. No son features, ni con retardo; se cargan solo para validarlas y documentarlas.
- **Target:** `z_t = log(y_t / y_{t-12})`, el crecimiento interanual en logaritmo. Es estacionario
  (los árboles no extrapolan por encima del máximo de train y la serie crece cada año) y la
  estacionalidad la aporta `y_{t-12}` al reconstruir: `ŷ_t = y_{t-12} · exp(ẑ_t)`.
- **Features de `t`:** solo de meses anteriores a `t` (retardos y ventanas sobre `z.shift(1)`) o
  del calendario de `t`. Los 24 primeros meses de train se gastan en calcularlas: la matriz de
  entrenamiento tiene 72 filas (2018-01 a 2023-12).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.preprocessing import StandardScaler

# --- Contrato del dataset (briefing §2 y §4) ----------------------------------------------------

EXPECTED_COLUMNS = ("month", "revenue_usd", "active_contracts", "avg_contract_value_usd", "business_line")
VALUE_COLUMNS = ("revenue_usd", "active_contracts", "avg_contract_value_usd")
BUSINESS_LINES = frozenset({"headhunting", "outsourcing", "training", "consolidated"})
TARGET_LINE = "consolidated"

# Política de nulos por columna: "fail" hace fallar la carga; "report" cuenta y sigue (sin imputar
# ni borrar la fila). `month` y `business_line` se cuentan en todo el CSV; el resto, en las filas
# `consolidated`.
MISSING_POLICY = {
    "month": "fail",  # sin mes no hay serie
    "business_line": "fail",  # sin línea no se sabe si la fila es `consolidated`
    "revenue_usd": "fail",  # el target: imputarlo inventaría un mes y su estacionalidad (§5)
    "active_contracts": "report",  # no es feature (fuga): solo se valida y se documenta
    "avg_contract_value_usd": "report",  # ídem
}

FIRST_MONTH = pd.Timestamp("2016-01-01")
LAST_MONTH = pd.Timestamp("2025-12-01")
TRAIN_END = pd.Timestamp("2023-12-01")
TEST_START = pd.Timestamp("2024-01-01")
TRAIN_MONTHS = 96
TEST_MONTHS = 24

# --- Features --------------------------------------------------------------------------------

TARGET_NAME = "yoy_log_ratio"
Z_LAGS = (1, 2, 3, 12)
ROLLING_WINDOWS = (3, 6, 12)
FEATURE_COLUMNS = (
    *(f"z_lag_{lag}" for lag in Z_LAGS),
    *(f"z_roll_mean_{window}" for window in ROLLING_WINDOWS),
    *(f"z_roll_std_{window}" for window in ROLLING_WINDOWS),
    "month_sin",
    "month_cos",
    "is_august",
    "is_jan_feb",
)


class SalesDataError(ValueError):
    """El CSV o la serie no cumplen el contrato del briefing."""


def _months(start: pd.Timestamp, end: pd.Timestamp) -> pd.DatetimeIndex:
    return pd.date_range(start, end, freq="MS")


def _format_months(months) -> str:
    return ", ".join(pd.Timestamp(month).strftime("%Y-%m") for month in months)


# --- Carga y validación ------------------------------------------------------------------------


def handle_missing(raw: pd.DataFrame) -> dict[str, int]:
    """Aplica `MISSING_POLICY` al CSV leído y devuelve el recuento de nulos por columna. Lanza
    `SalesDataError` si hay nulos en una columna "fail"; las columnas "report" no se tocan: ni se
    imputan ni se borran sus filas."""
    key_columns = [column for column in EXPECTED_COLUMNS if column not in VALUE_COLUMNS]
    report = {column: int(raw[column].isna().sum()) for column in key_columns}
    consolidated = raw.loc[raw["business_line"] == TARGET_LINE] if not report["business_line"] else raw.iloc[:0]
    report |= {column: int(consolidated[column].isna().sum()) for column in VALUE_COLUMNS}
    report = {column: report[column] for column in EXPECTED_COLUMNS}

    fatal = {column: count for column, count in report.items() if count and MISSING_POLICY[column] == "fail"}
    if fatal:
        detail = ", ".join(f"{column}: {count}" for column, count in fatal.items())
        raise SalesDataError(f"valores nulos que no se imputan ({detail}); el briefing (§5) exige los 120 meses")
    return report


def load_sales_with_report(path: str | Path) -> tuple[pd.DataFrame, dict[str, int]]:
    """Como `load_sales`, y además el informe de nulos de `handle_missing`."""
    raw = pd.read_csv(path)

    missing = [column for column in EXPECTED_COLUMNS if column not in raw.columns]
    if missing:
        raise SalesDataError(f"faltan columnas en el CSV: {', '.join(missing)}")

    report = handle_missing(raw)

    unknown = sorted(set(raw["business_line"]) - BUSINESS_LINES)
    if unknown:
        raise SalesDataError(f"línea de negocio desconocida: {', '.join(map(str, unknown))}")

    rows = raw.loc[raw["business_line"] == TARGET_LINE, list(EXPECTED_COLUMNS[:-1])]
    if rows.empty:
        raise SalesDataError(f"el CSV no tiene filas '{TARGET_LINE}'")

    for column in VALUE_COLUMNS:
        if not pd.api.types.is_numeric_dtype(rows[column]):
            raise SalesDataError(f"la columna {column} no es numérica")

    try:
        months = pd.to_datetime(rows["month"], format="%Y-%m-%d")
    except (ValueError, TypeError) as exc:
        raise SalesDataError("la columna month no tiene el formato YYYY-MM-01") from exc
    if (months.dt.day != 1).any():
        raise SalesDataError(f"meses que no empiezan el día 1: {_format_months(months[months.dt.day != 1])}")

    duplicated = months[months.duplicated()]
    if not duplicated.empty:
        raise SalesDataError(f"meses repetidos: {_format_months(sorted(set(duplicated)))}")

    expected = _months(FIRST_MONTH, LAST_MONTH)
    absent = expected.difference(pd.DatetimeIndex(months))
    if not absent.empty:
        raise SalesDataError(f"faltan meses: {_format_months(absent)}")
    extra = pd.DatetimeIndex(months).difference(expected)
    if not extra.empty:
        raise SalesDataError(f"meses fuera de {FIRST_MONTH:%Y-%m}..{LAST_MONTH:%Y-%m}: {_format_months(extra)}")

    not_positive = months[(rows["revenue_usd"] <= 0).to_numpy()]
    if not not_positive.empty:
        raise SalesDataError(f"revenue_usd no positivo en: {_format_months(not_positive)}")

    frame = rows.drop(columns="month").set_axis(pd.DatetimeIndex(months, name="month"), axis=0)
    return frame.sort_index(), report


def load_sales(path: str | Path) -> pd.DataFrame:
    """Lee el CSV y devuelve las filas `consolidated` con índice mensual (`month`, inicio de mes) y
    las columnas `revenue_usd`, `active_contracts` y `avg_contract_value_usd`, sin modificar ningún
    valor. Lanza `SalesDataError` si falta una columna, hay una línea de negocio desconocida, no hay
    filas `consolidated`, hay un nulo de los que no se admiten (`handle_missing`), un mes mal
    formado, repetido o fuera de 2016-01..2025-12, falta un mes o algún ingreso no es positivo."""
    return load_sales_with_report(path)[0]


def null_counts(frame: pd.DataFrame) -> dict[str, int]:
    """Nulos por columna de valores del dataset cargado (en `revenue_usd`, siempre 0)."""
    return {column: int(frame[column].isna().sum()) for column in VALUE_COLUMNS}


# --- Split 8/2 años ----------------------------------------------------------------------------


def _require_full_series(frame: pd.DataFrame) -> None:
    if not frame.index.equals(_months(FIRST_MONTH, LAST_MONTH)):
        raise SalesDataError(
            f"se esperaban los {TRAIN_MONTHS + TEST_MONTHS} meses de {FIRST_MONTH:%Y-%m} a {LAST_MONTH:%Y-%m}, "
            "consecutivos y en orden (usa load_sales)"
        )


def split_train_test(frame: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Train = 2016-01..2023-12 (96 meses) y test = 2024-01..2025-12 (24 meses), por fecha y sin
    barajar. Solo admite la serie completa y ordenada que devuelve `load_sales`."""
    _require_full_series(frame)
    train = frame.loc[:TRAIN_END].copy()
    test = frame.loc[TEST_START:].copy()
    if len(train) != TRAIN_MONTHS or len(test) != TEST_MONTHS:  # defensa: lo garantiza el índice
        raise SalesDataError(f"split inesperado: {len(train)}/{len(test)}")
    return train, test


# --- Target y features causales ----------------------------------------------------------------


def _require_monthly(series: pd.Series) -> None:
    index = series.index
    if not isinstance(index, pd.DatetimeIndex) or index.empty or not index.equals(_months(index[0], index[-1])):
        raise SalesDataError("la serie necesita un índice mensual consecutivo y ordenado (inicio de mes)")


def yoy_log_ratio(revenue: pd.Series) -> pd.Series:
    """`z_t = log(y_t / y_{t-12})`: nulo en los 12 primeros meses de la serie."""
    _require_monthly(revenue)
    return np.log(revenue / revenue.shift(12)).rename(TARGET_NAME)


def build_features(revenue: pd.Series) -> pd.DataFrame:
    """Features de cada mes `t`, calculadas solo con `z` hasta `t-1` y con el calendario de `t`:

    - `z_lag_k`: `z_{t-k}` para k en 1, 2, 3 y 12 (el de 12 recoge la alternancia anual del
      crecimiento sin codificarla a mano).
    - `z_roll_mean_w` / `z_roll_std_w`: media y desviación (ddof=1) de `z_{t-w}..z_{t-1}`, para w en
      3, 6 y 12; nulas hasta tener la ventana completa.
    - `month_sin`, `month_cos`: el mes en el círculo (diciembre junto a enero).
    - `is_august`, `is_jan_feb`: los meses de caída y de alza del briefing (§4).

    Ninguna es una columna del CSV ni el ingreso del propio mes."""
    z = yoy_log_ratio(revenue)
    past = z.shift(1)
    month = revenue.index.month
    angle = 2 * np.pi * (month - 1) / 12
    columns = {f"z_lag_{lag}": z.shift(lag) for lag in Z_LAGS}
    for window in ROLLING_WINDOWS:
        columns[f"z_roll_mean_{window}"] = past.rolling(window, min_periods=window).mean()
    for window in ROLLING_WINDOWS:
        columns[f"z_roll_std_{window}"] = past.rolling(window, min_periods=window).std()
    columns["month_sin"] = pd.Series(np.sin(angle), index=revenue.index)
    columns["month_cos"] = pd.Series(np.cos(angle), index=revenue.index)
    columns["is_august"] = pd.Series((month == 8).astype(int), index=revenue.index)
    columns["is_jan_feb"] = pd.Series(np.isin(month, (1, 2)).astype(int), index=revenue.index)
    return pd.DataFrame(columns, index=revenue.index)[list(FEATURE_COLUMNS)]


def supervised_rows(revenue: pd.Series) -> tuple[pd.DataFrame, pd.Series]:
    """Features y target de una serie mensual, solo las filas completas (sin los 24 primeros meses)."""
    features = build_features(revenue)
    target = yoy_log_ratio(revenue)
    complete = features.notna().all(axis=1) & target.notna()
    return features.loc[complete], target.loc[complete]


def training_data(frame: pd.DataFrame) -> tuple[pd.DataFrame, pd.Series]:
    """`X_train` e `y_train` (= `z`) solo con los meses de train y solo las filas completas:
    2018-01..2023-12, 72 filas. El test no interviene en ningún cálculo."""
    train, _ = split_train_test(frame)
    return supervised_rows(train["revenue_usd"])


def fit_scaler(features: pd.DataFrame) -> StandardScaler:
    """`StandardScaler` ajustado solo con las features que recibe (las de train). El modelo lo
    llevará dentro de un `Pipeline` ajustado con las mismas filas; a un árbol no le cambia nada,
    porque una transformación afín creciente conserva el orden de cada feature."""
    return StandardScaler().fit(features)


# --- Predicción recursiva, backtest y banda ------------------------------------------------------
# Funciones puras: el modelo llega como parámetro (cualquier objeto con `predict(X)`, o una función
# que crea uno sin ajustar) y no hay E/S.

HORIZON = TEST_MONTHS
WARMUP_MONTHS = 24  # las features de `t` necesitan `y` de `t-24` a `t-1`
BACKTEST_FIRST_ORIGIN = pd.Timestamp("2020-12-01")
BACKTEST_LAST_ORIGIN = pd.Timestamp("2022-12-01")
HORIZON_GROUPS = ((1, 6), (7, 12), (13, 18), (19, 24))
BAND_QUANTILES = (0.10, 0.90)


def _next_month(month: pd.Timestamp, steps: int = 1) -> pd.Timestamp:
    return pd.Timestamp(month) + pd.DateOffset(months=steps)


def _months_between(start: pd.Timestamp, end: pd.Timestamp) -> int:
    return (end.year - start.year) * 12 + end.month - start.month


def recursive_forecast(model, history: pd.Series, start: pd.Timestamp, horizon: int) -> pd.Series:
    """Predice `horizon` meses desde `start`, de uno en uno. Las features de cada mes salen de la
    historia real **anterior a `start`** y de las predicciones ya hechas; cualquier valor de
    `history` desde `start` en adelante se descarta antes de empezar, así que pasar la serie completa
    no cambia nada. Reconstruye cada mes con `ŷ_t = y_{t-12} · exp(ẑ_t)`, donde `y_{t-12}` es real
    o predicho según el caso. Lanza `SalesDataError` si la historia no llega hasta el mes anterior a
    `start`, tiene menos de 24 meses o tiene nulos."""
    start = pd.Timestamp(start)
    _require_monthly(history)
    past = history.loc[history.index < start]
    if past.empty or past.index[-1] != _next_month(start, -1):
        raise SalesDataError(f"la historia tiene que llegar hasta {_next_month(start, -1):%Y-%m}")
    if len(past) < WARMUP_MONTHS or past.iloc[-WARMUP_MONTHS:].isna().any():
        raise SalesDataError(f"hacen falta {WARMUP_MONTHS} meses completos antes de {start:%Y-%m}")

    values = [float(value) for value in past.iloc[-WARMUP_MONTHS:]]
    months = pd.date_range(start, periods=horizon, freq="MS")
    predictions = []
    for month in months:
        # Solo los 24 meses anteriores (reales o predichos) y el mes `t` vacío: build_features no lo lee.
        window = pd.Series([*values[-WARMUP_MONTHS:], np.nan],
                           index=pd.date_range(end=month, periods=WARMUP_MONTHS + 1, freq="MS"))
        row = build_features(window).iloc[[-1]]
        growth = float(np.asarray(model.predict(row))[0])
        prediction = values[-12] * float(np.exp(growth))
        values.append(prediction)
        predictions.append(prediction)
    return pd.Series(predictions, index=months, name="forecast_usd")


def backtest_residuals(
    make_model,
    revenue: pd.Series,
    first_origin: pd.Timestamp = BACKTEST_FIRST_ORIGIN,
    last_origin: pd.Timestamp = BACKTEST_LAST_ORIGIN,
    max_horizon: int = HORIZON,
) -> pd.DataFrame:
    """Backtest walk-forward **solo con train**: para cada origen mensual, ajusta un modelo nuevo
    (`make_model()`) con los meses hasta el origen, predice de forma recursiva hasta el final de la
    serie (como mucho `max_horizon` meses) y guarda `residual = log(y / ŷ)` por horizonte. Lanza
    `SalesDataError` si la serie incluye algún mes posterior a 2023-12."""
    _require_monthly(revenue)
    end = revenue.index[-1]
    if end > TRAIN_END:
        raise SalesDataError(f"el backtest solo usa train: la serie llega a {end:%Y-%m} (máximo {TRAIN_END:%Y-%m})")
    records = []
    for origin in pd.date_range(first_origin, last_origin, freq="MS"):
        horizon = min(max_horizon, _months_between(origin, end))
        if horizon < 1:
            continue
        history = revenue.loc[:origin]
        X, y = supervised_rows(history)
        model = make_model().fit(X, y)
        forecast = recursive_forecast(model, history, _next_month(origin), horizon)
        for step, (month, predicted) in enumerate(forecast.items(), start=1):
            actual = float(revenue.loc[month])
            records.append({"origin": origin, "month": month, "horizon": step, "actual": actual,
                            "forecast": predicted, "residual": float(np.log(actual / predicted))})
    return pd.DataFrame.from_records(records, columns=["origin", "month", "horizon", "actual", "forecast", "residual"])


def prediction_band(
    residuals: pd.DataFrame,
    groups: tuple[tuple[int, int], ...] = HORIZON_GROUPS,
    quantiles: tuple[float, float] = BAND_QUANTILES,
) -> pd.DataFrame:
    """Cuantiles de los residuos (en log) por grupo de horizonte, uno por horizonte de 1 al final del
    último grupo. `q_low_raw`/`q_high_raw` son los del grupo; `q_low`/`q_high` se ajustan para que la
    banda nunca se estreche al alargar el horizonte (mínimo y máximo acumulados). Cuantiles de numpy
    con interpolación lineal."""
    rows = []
    for first, last in groups:
        values = residuals.loc[residuals["horizon"].between(first, last), "residual"].to_numpy(float)
        if values.size == 0:
            raise SalesDataError(f"no hay residuos para los horizontes {first}-{last}")
        low, high = np.quantile(values, quantiles)
        rows += [{"horizon": h, "group": f"{first}-{last}", "n_residuals": int(values.size),
                  "q_low_raw": float(low), "q_high_raw": float(high)} for h in range(first, last + 1)]
    band = pd.DataFrame.from_records(rows).set_index("horizon")
    band["q_low"] = band["q_low_raw"].cummin()
    band["q_high"] = band["q_high_raw"].cummax()
    return band


def apply_band(forecast: pd.Series, band: pd.DataFrame) -> pd.DataFrame:
    """Límites en USD: `ŷ · exp(q_low)` y `ŷ · exp(q_high)` con los cuantiles de cada horizonte."""
    horizons = np.arange(1, len(forecast) + 1)
    return pd.DataFrame({
        "low": forecast.to_numpy() * np.exp(band.loc[horizons, "q_low"].to_numpy()),
        "high": forecast.to_numpy() * np.exp(band.loc[horizons, "q_high"].to_numpy()),
    }, index=forecast.index)


class _SingleTree:
    """Un árbol del bosque con los pasos previos del `Pipeline` (el escalado), para predecir solo."""

    def __init__(self, preprocessing, tree) -> None:
        self.preprocessing = preprocessing
        self.tree = tree

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        return self.tree.predict(self.preprocessing.transform(X))


def tree_models(pipeline) -> list[_SingleTree]:
    """Cada árbol de un `Pipeline(..., RandomForestRegressor)` ajustado, como modelo independiente."""
    preprocessing, forest = pipeline[:-1], pipeline[-1]
    return [_SingleTree(preprocessing, tree) for tree in forest.estimators_]


def ensemble_band(models, history: pd.Series, start: pd.Timestamp, horizon: int,
                  quantiles: tuple[float, float] = BAND_QUANTILES) -> pd.DataFrame:
    """Banda de comparación: la recursión completa con cada modelo (p. ej. cada árbol) y, mes a mes,
    los cuantiles de esas trayectorias. Solo mide cuánto discrepan los árboles entre sí: no incluye
    el ruido del propio ingreso ni se contrasta fuera de muestra."""
    paths = pd.concat([recursive_forecast(model, history, start, horizon) for model in models], axis=1)
    return pd.DataFrame({
        "low": paths.quantile(quantiles[0], axis=1),
        "high": paths.quantile(quantiles[1], axis=1),
    })


# --- Referencias y métricas (paso 5) -------------------------------------------------------------
# Funciones puras y sin E/S. Los porcentajes salen en puntos porcentuales (8.1 = 8,1 %).

PSI_BINS = 10
PSI_EPSILON = 1e-4


def _last_year(history: pd.Series, start: pd.Timestamp) -> np.ndarray:
    """Los 12 meses reales anteriores a `start` (de `start-12` a `start-1`)."""
    start = pd.Timestamp(start)
    _require_monthly(history)
    past = history.loc[history.index < start]
    if past.empty or past.index[-1] != _next_month(start, -1) or len(past) < 12 or past.iloc[-12:].isna().any():
        raise SalesDataError(f"hacen falta los 12 meses completos anteriores a {start:%Y-%m}")
    return past.iloc[-12:].to_numpy(dtype=float)


def repeat_last_year_forecast(history: pd.Series, start: pd.Timestamp, horizon: int) -> pd.Series:
    """Referencia «repetir 2023»: cada mes vale lo mismo que ese mes en los 12 meses anteriores a
    `start`, también en el segundo año. Solo lee la historia anterior a `start`."""
    last_year = _last_year(history, start)
    months = pd.date_range(pd.Timestamp(start), periods=horizon, freq="MS")
    return pd.Series([last_year[i % 12] for i in range(horizon)], index=months, name="repeat_last_year_usd")


def mean_growth_forecast(history: pd.Series, start: pd.Timestamp, horizon: int) -> pd.Series:
    """Referencia «2023 × crecimiento medio de train»: `y_{mes de 2023} · exp(k · z̄)`, con `z̄` la
    media de `log(y_t / y_{t-12})` en la historia anterior a `start` y `k` = 1 en el primer año y 2
    en el segundo. Solo lee la historia anterior a `start`."""
    start = pd.Timestamp(start)
    last_year = _last_year(history, start)
    growth = float(yoy_log_ratio(history.loc[history.index < start]).mean())
    months = pd.date_range(start, periods=horizon, freq="MS")
    values = [last_year[i % 12] * float(np.exp(growth * (i // 12 + 1))) for i in range(horizon)]
    return pd.Series(values, index=months, name="mean_growth_usd")


def implied_growth(forecast: pd.Series, history: pd.Series) -> pd.Series:
    """El `ẑ_t = log(ŷ_t / base_t)` de una predicción recursiva, donde `base_t` es el real si
    `t-12` es anterior al primer mes predicho y la predicción de `t-12` si no. Es el crecimiento que
    predijo el modelo dentro de la recursión."""
    past = history.loc[history.index < forecast.index[0]]
    combined = pd.concat([past, forecast])
    _require_monthly(combined)
    return np.log(combined / combined.shift(12)).loc[forecast.index].rename("implied_growth")


def _paired(actual, predicted) -> tuple[np.ndarray, np.ndarray]:
    """Dos vectores 1-D, finitos y del mismo tamaño. Si llegan como `Series`, tienen que tener los
    mismos meses y se ordenan por fecha (el desempate del Gini depende de ese orden)."""
    if isinstance(actual, pd.Series) and isinstance(predicted, pd.Series):
        if not actual.index.sort_values().equals(predicted.index.sort_values()):
            raise SalesDataError("real y predicción tienen que cubrir los mismos meses")
        actual = actual.sort_index()
        predicted = predicted.loc[actual.index]
    a = np.asarray(actual, dtype=float)
    p = np.asarray(predicted, dtype=float)
    if a.ndim != 1 or a.shape != p.shape or a.size == 0:
        raise SalesDataError("real y predicción tienen que ser vectores del mismo tamaño, no vacíos")
    if not (np.isfinite(a).all() and np.isfinite(p).all()):
        raise SalesDataError("real y predicción tienen que ser finitos (sin nulos)")
    return a, p


def mse(actual, predicted) -> float:
    """Error cuadrático medio, en unidades al cuadrado (USD²)."""
    a, p = _paired(actual, predicted)
    return float(np.mean((p - a) ** 2))


def rmse(actual, predicted) -> float:
    """Raíz del MSE, en las unidades de la serie."""
    return float(np.sqrt(mse(actual, predicted)))


def rmse_pct_of_mean(actual, predicted) -> float:
    """RMSE / media del real × 100. (Un «MSE en %» no tiene sentido: el MSE está en USD².)"""
    a, _ = _paired(actual, predicted)
    return 100 * rmse(actual, predicted) / float(np.mean(a))


def mae(actual, predicted) -> float:
    """Error absoluto medio, en las unidades de la serie."""
    a, p = _paired(actual, predicted)
    return float(np.mean(np.abs(p - a)))


def mape(actual, predicted) -> float:
    """Media de |pred − real| / |real| × 100. Falla si algún real es cero."""
    a, p = _paired(actual, predicted)
    if (a == 0).any():
        raise SalesDataError("MAPE sin definir: hay un real igual a cero")
    return float(100 * np.mean(np.abs(p - a) / np.abs(a)))


def bias(actual, predicted) -> float:
    """Media de pred − real: > 0 si la predicción se pasa, < 0 si se queda corta."""
    a, p = _paired(actual, predicted)
    return float(np.mean(p - a))


def bias_pct(actual, predicted) -> float:
    """El sesgo en % de la media del real."""
    a, _ = _paired(actual, predicted)
    return 100 * bias(actual, predicted) / float(np.mean(a))


def r2(actual, predicted) -> float:
    """Coeficiente de determinación: `1 − SS_res / SS_tot`, con la media del propio real. Se
    reporta como «K2 Score» (suposición: K2 = R²)."""
    a, p = _paired(actual, predicted)
    total = float(np.sum((a - a.mean()) ** 2))
    if total == 0:
        raise SalesDataError("R² sin definir: el real es constante")
    return 1 - float(np.sum((a - p) ** 2)) / total


def _gini(actual: np.ndarray, score: np.ndarray) -> float:
    # Orden por `score` descendente; en un empate va primero la posición más baja (el mes más antiguo).
    order = np.lexsort((np.arange(actual.size), -score))
    cumulative = np.cumsum(actual[order]) / actual.sum()
    return float((cumulative.sum() - (actual.size + 1) / 2) / actual.size)


def normalized_gini(actual, predicted) -> float:
    """`Gini(real, pred) / Gini(real, real)`: 1 si la predicción ordena los meses igual que el real,
    −1 si los ordena al revés. Solo mide el orden, no el nivel. Desempate estable por fecha."""
    a, p = _paired(actual, predicted)
    perfect = _gini(a, a)
    if perfect == 0:
        raise SalesDataError("Gini sin definir: el real no permite ordenar los meses")
    return _gini(a, p) / perfect


def psi_bin_counts(expected, actual, bins: int = PSI_BINS) -> tuple[np.ndarray, np.ndarray]:
    """Cuántos valores de `expected` y de `actual` caen en cada bin del PSI: deciles de `expected`
    (cuantiles de numpy con interpolación lineal; los bordes repetidos se funden), con los extremos
    abiertos y cada bin cerrado por la derecha."""
    e = np.asarray(expected, dtype=float)
    a = np.asarray(actual, dtype=float)
    if e.ndim != 1 or a.ndim != 1 or e.size == 0 or a.size == 0:
        raise SalesDataError("el PSI necesita dos vectores 1-D no vacíos")
    if not (np.isfinite(e).all() and np.isfinite(a).all()):
        raise SalesDataError("el PSI necesita valores finitos (sin nulos)")
    edges = np.unique(np.quantile(e, np.linspace(0, 1, bins + 1)[1:-1]))
    return tuple(np.bincount(np.searchsorted(edges, values, side="left"), minlength=edges.size + 1)
                 for values in (e, a))


def psi(expected, actual, bins: int = PSI_BINS, epsilon: float = PSI_EPSILON) -> float:
    """Population Stability Index de `actual` frente a `expected`: `Σ (a − e) · ln(a / e)` con las
    proporciones de cada bin de `psi_bin_counts`. Un bin vacío vale `epsilon` en vez de 0 (sin
    renormalizar): con pocos puntos, cada bin vacío suma ≈ 0,69 al PSI."""
    e_counts, a_counts = psi_bin_counts(expected, actual, bins)
    e_share, a_share = (np.where(counts == 0, epsilon, counts / counts.sum()) for counts in (e_counts, a_counts))
    return float(np.sum((a_share - e_share) * np.log(a_share / e_share)))


def band_coverage(actual, low, high) -> float:
    """% de meses con el real dentro de la banda, límites incluidos."""
    a, lo = _paired(actual, low)
    _, hi = _paired(actual, high)
    if (lo > hi).any():
        raise SalesDataError("la banda tiene algún límite inferior por encima del superior")
    return float(100 * np.mean((a >= lo) & (a <= hi)))
