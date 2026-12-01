"""Tests del modelo de predicción de ventas (`data/forecasting/sales_forecasting.py`): carga y
validación del CSV, split 8/2 años y ausencia de fuga en las features y en el escalado.

Con el entorno de la raíz (pandas, numpy y scikit-learn; sin Prefect), desde la raíz:

    uv run python -m pytest tests/pipelines/test_sales_forecast.py

Sin `__init__.py` (ver `conftest.py`). El dataset es `data/raw/nexova_sales.csv`, sintético y
determinista; los casos de error trabajan sobre copias en `tmp_path`, nunca sobre el original.
"""

import hashlib
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[2]
FORECASTING_DIR = str(ROOT / "data" / "forecasting")
if FORECASTING_DIR not in sys.path:
    sys.path.insert(0, FORECASTING_DIR)

import sales_forecasting as sf  # noqa: E402

DATASET = ROOT / "data" / "raw" / "nexova_sales.csv"
LEAKY_OR_RAW_COLUMNS = {"revenue_usd", "active_contracts", "avg_contract_value_usd", "business_line", "month"}


@pytest.fixture(scope="module")
def sales() -> pd.DataFrame:
    return sf.load_sales(DATASET)


@pytest.fixture
def write_csv(tmp_path: Path):
    """Escribe una variante del CSV original (lista de líneas sin la cabecera) y devuelve su ruta."""
    header, *rows = DATASET.read_text(encoding="utf-8").splitlines()

    def build(transform) -> Path:
        path = tmp_path / "sales.csv"
        path.write_text("\n".join([header, *transform(list(rows))]) + "\n", encoding="utf-8")
        return path

    return build


def _months(start: str, end: str) -> pd.DatetimeIndex:
    return pd.date_range(start, end, freq="MS")


# --- Carga y validación ------------------------------------------------------------------------


def test_the_dataset_loads_as_120_consecutive_consolidated_months(sales: pd.DataFrame) -> None:
    assert len(sales) == 120
    assert sales.index.equals(_months("2016-01-01", "2025-12-01"))
    assert list(sales.columns) == ["revenue_usd", "active_contracts", "avg_contract_value_usd"]


def test_loading_counts_zero_nulls_and_modifies_nothing(sales: pd.DataFrame) -> None:
    digest_before = hashlib.sha256(DATASET.read_bytes()).hexdigest()
    loaded = sf.load_sales(DATASET)
    assert hashlib.sha256(DATASET.read_bytes()).hexdigest() == digest_before

    assert sf.null_counts(loaded) == {"revenue_usd": 0, "active_contracts": 0, "avg_contract_value_usd": 0}
    assert sf.load_sales_with_report(DATASET)[1] == {column: 0 for column in sf.EXPECTED_COLUMNS}

    raw = pd.read_csv(DATASET)
    raw = raw[raw["business_line"] == "consolidated"]
    np.testing.assert_array_equal(loaded["revenue_usd"].to_numpy(), raw["revenue_usd"].to_numpy())
    np.testing.assert_array_equal(loaded["active_contracts"].to_numpy(), raw["active_contracts"].to_numpy())
    np.testing.assert_array_equal(loaded["avg_contract_value_usd"].to_numpy(), raw["avg_contract_value_usd"].to_numpy())
    assert list(loaded.index.strftime("%Y-%m-%d")) == list(raw["month"])


def test_loading_fails_with_a_missing_month(write_csv) -> None:
    path = write_csv(lambda rows: [row for row in rows if not row.startswith("2020-06-01")])
    with pytest.raises(sf.SalesDataError, match="2020-06"):
        sf.load_sales(path)


def test_loading_fails_with_a_duplicated_month(write_csv) -> None:
    path = write_csv(lambda rows: rows + [next(row for row in rows if row.startswith("2019-03-01"))])
    with pytest.raises(sf.SalesDataError, match="2019-03"):
        sf.load_sales(path)


@pytest.mark.parametrize("revenue", ["0", "0.0", "-1.5"])
def test_loading_fails_with_revenue_not_positive(write_csv, revenue: str) -> None:
    def replace(rows: list[str]) -> list[str]:
        return [
            ",".join([parts[0], revenue, *parts[2:]]) if row.startswith("2021-08-01") else row
            for row in rows
            for parts in [row.split(",")]
        ]

    with pytest.raises(sf.SalesDataError, match="revenue_usd"):
        sf.load_sales(write_csv(replace))


def _blank(month: str, column: int):
    def transform(rows: list[str]) -> list[str]:
        out = []
        for row in rows:
            parts = row.split(",")
            if parts[0] == month:
                parts[column] = ""
            out.append(",".join(parts))
        return out

    return transform


def test_a_null_revenue_fails_the_load(write_csv) -> None:
    """`revenue_usd` es el target: imputarlo inventaría un mes y su estacionalidad, y el briefing
    (§5) exige los 120 meses."""
    with pytest.raises(sf.SalesDataError, match=r"nulos.*revenue_usd: 1"):
        sf.load_sales(write_csv(_blank("2018-05-01", 1)))


@pytest.mark.parametrize("column", ["month", "business_line"])
def test_a_null_month_or_business_line_fails_the_load(write_csv, column: str) -> None:
    position = sf.EXPECTED_COLUMNS.index(column)
    with pytest.raises(sf.SalesDataError, match=rf"nulos.*{column}: 1"):
        sf.load_sales(write_csv(_blank("2018-05-01", position)))


@pytest.mark.parametrize("column", ["active_contracts", "avg_contract_value_usd"])
def test_a_null_in_a_non_feature_column_is_reported_and_left_untouched(write_csv, column: str) -> None:
    """No son features: se informa del recuento y se sigue, sin imputar ni borrar la fila."""
    path = write_csv(_blank("2018-05-01", sf.EXPECTED_COLUMNS.index(column)))
    loaded, report = sf.load_sales_with_report(path)

    assert report == {name: int(name == column) for name in sf.EXPECTED_COLUMNS}
    assert sf.null_counts(loaded) == {name: int(name == column) for name in sf.VALUE_COLUMNS}
    assert len(loaded) == 120
    assert pd.isna(loaded.loc["2018-05-01", column])

    raw = pd.read_csv(path)
    raw = raw[raw["business_line"] == "consolidated"]
    for name in sf.VALUE_COLUMNS:
        np.testing.assert_array_equal(loaded[name].to_numpy(), raw[name].to_numpy())


def test_loading_fails_without_an_expected_column(write_csv) -> None:
    def drop_last_column(rows: list[str]) -> list[str]:
        return [row.rsplit(",", 1)[0] for row in rows]

    path = write_csv(drop_last_column)
    text = path.read_text(encoding="utf-8").splitlines()
    path.write_text("\n".join([text[0].rsplit(",", 1)[0], *text[1:]]) + "\n", encoding="utf-8")
    with pytest.raises(sf.SalesDataError, match="business_line"):
        sf.load_sales(path)


def test_only_consolidated_rows_are_used(write_csv, sales: pd.DataFrame) -> None:
    other_lines = [
        "2016-01-01,354000.0,98,3612.24,outsourcing",
        "2016-01-01,276000.0,76,3631.58,headhunting",
        "2016-01-01,158000.0,44,3590.91,training",
    ]
    loaded = sf.load_sales(write_csv(lambda rows: rows + other_lines))
    pd.testing.assert_frame_equal(loaded, sales)


def test_loading_fails_with_an_unknown_business_line(write_csv) -> None:
    path = write_csv(lambda rows: rows + ["2016-01-01,1.0,1,1.0,retail"])
    with pytest.raises(sf.SalesDataError, match="retail"):
        sf.load_sales(path)


def test_loading_fails_without_consolidated_rows(write_csv) -> None:
    path = write_csv(lambda rows: [row.replace("consolidated", "training") for row in rows])
    with pytest.raises(sf.SalesDataError, match="consolidated"):
        sf.load_sales(path)


# --- Split 8/2 años ----------------------------------------------------------------------------


def test_split_is_96_train_months_and_24_test_months_with_exact_bounds(sales: pd.DataFrame) -> None:
    train, test = sf.split_train_test(sales)
    assert len(train) == 96
    assert len(test) == 24
    assert train.index[0] == pd.Timestamp("2016-01-01")
    assert train.index[-1] == pd.Timestamp("2023-12-01")
    assert test.index[0] == pd.Timestamp("2024-01-01")
    assert test.index[-1] == pd.Timestamp("2025-12-01")


def test_split_does_not_overlap_is_ordered_and_covers_every_month(sales: pd.DataFrame) -> None:
    train, test = sf.split_train_test(sales)
    assert train.index.intersection(test.index).empty
    assert train.index.is_monotonic_increasing and test.index.is_monotonic_increasing
    assert train.index.max() < test.index.min()
    assert train.index.append(test.index).equals(_months("2016-01-01", "2025-12-01"))
    pd.testing.assert_frame_equal(pd.concat([train, test]), sales)


def test_split_rejects_a_series_that_is_not_the_validated_ten_years(sales: pd.DataFrame) -> None:
    with pytest.raises(sf.SalesDataError):
        sf.split_train_test(sales.drop(pd.Timestamp("2022-02-01")))
    with pytest.raises(sf.SalesDataError):
        sf.split_train_test(sales.iloc[::-1])


# --- Features y ausencia de fuga ---------------------------------------------------------------


def test_the_target_is_the_year_over_year_log_ratio(sales: pd.DataFrame) -> None:
    target = sf.yoy_log_ratio(sales["revenue_usd"])
    assert target.loc[:"2016-12-01"].isna().all()
    assert target.loc["2017-01-01"] == pytest.approx(np.log(854473.93 / 787980.89))
    assert target.loc["2025-12-01"] == pytest.approx(np.log(982197.36 / 950932.40))


def test_no_feature_is_a_raw_or_leaky_column(sales: pd.DataFrame) -> None:
    features = sf.build_features(sales["revenue_usd"])
    assert set(features.columns).isdisjoint(LEAKY_OR_RAW_COLUMNS)
    assert list(features.columns) == list(sf.FEATURE_COLUMNS)
    X_train, _ = sf.training_data(sales)
    assert list(X_train.columns) == list(sf.FEATURE_COLUMNS)


@pytest.mark.parametrize("month", ["2018-01-01", "2019-08-01", "2021-02-01", "2023-12-01"])
def test_features_of_a_month_do_not_use_its_own_or_later_revenue(sales: pd.DataFrame, month: str) -> None:
    """Cambiar los ingresos desde el mes `t` en adelante (incluido el propio `t`) no cambia ninguna
    feature hasta `t` inclusive: todas salen de meses anteriores o del calendario."""
    revenue = sales["revenue_usd"]
    altered = revenue.copy()
    altered.loc[month:] = altered.loc[month:] * 3.0
    original = sf.build_features(revenue).loc[:month]
    changed = sf.build_features(altered).loc[:month]
    pd.testing.assert_frame_equal(changed, original)


def test_the_training_matrix_has_72_complete_rows_from_2018_01_to_2023_12(sales: pd.DataFrame) -> None:
    X_train, y_train = sf.training_data(sales)
    assert X_train.index.equals(_months("2018-01-01", "2023-12-01"))
    assert y_train.index.equals(X_train.index)
    assert int(X_train.isna().sum().sum()) == 0
    assert int(y_train.isna().sum()) == 0
    pd.testing.assert_series_equal(y_train, sf.yoy_log_ratio(sales["revenue_usd"]).loc[X_train.index], check_names=False)


@pytest.mark.parametrize("corruption", ["scale", "nan", "negative"])
def test_corrupting_the_test_period_changes_neither_the_training_data_nor_the_scaler(
    sales: pd.DataFrame, corruption: str
) -> None:
    test_months = slice("2024-01-01", "2025-12-01")
    corrupted = sales.copy()
    if corruption == "scale":
        corrupted.loc[test_months] = corrupted.loc[test_months] * 1000
    elif corruption == "nan":
        corrupted.loc[test_months] = np.nan
    else:
        corrupted.loc[test_months] = -corrupted.loc[test_months]

    X_clean, y_clean = sf.training_data(sales)
    X_bad, y_bad = sf.training_data(corrupted)
    pd.testing.assert_frame_equal(X_bad, X_clean)
    pd.testing.assert_series_equal(y_bad, y_clean)

    scaler_clean = sf.fit_scaler(X_clean)
    scaler_bad = sf.fit_scaler(X_bad)
    assert scaler_clean.n_samples_seen_ == scaler_bad.n_samples_seen_ == 72
    np.testing.assert_array_equal(scaler_bad.mean_, scaler_clean.mean_)
    np.testing.assert_array_equal(scaler_bad.scale_, scaler_clean.scale_)
    np.testing.assert_allclose(scaler_clean.mean_, X_clean.mean().to_numpy())
