"""Modelo de predicción de ventas de Nexova: carga, validación, split 8/2 años y features causales.

Briefing: `docs/sales-forecasting/briefing.md` (§2, §4 y §5). Lo usa `scripts/train_sales_forecast.py`
(capa fina) y lo prueba `tests/pipelines/test_sales_forecast.py`. Sin E/S salvo `load_sales`, que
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


def training_data(frame: pd.DataFrame) -> tuple[pd.DataFrame, pd.Series]:
    """`X_train` e `y_train` (= `z`) solo con los meses de train y solo las filas completas:
    2018-01..2023-12, 72 filas. El test no interviene en ningún cálculo."""
    train, _ = split_train_test(frame)
    revenue = train["revenue_usd"]
    features = build_features(revenue)
    target = yoy_log_ratio(revenue)
    complete = features.notna().all(axis=1) & target.notna()
    return features.loc[complete], target.loc[complete]


def fit_scaler(features: pd.DataFrame) -> StandardScaler:
    """`StandardScaler` ajustado solo con las features que recibe (las de train). El modelo lo
    llevará dentro de un `Pipeline` ajustado con las mismas filas; a un árbol no le cambia nada,
    porque una transformación afín creciente conserva el orden de cada feature."""
    return StandardScaler().fit(features)
