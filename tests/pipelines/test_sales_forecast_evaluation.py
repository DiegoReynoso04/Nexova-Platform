"""Tests de la evaluación técnica del modelo de predicción de ventas
(`data/forecasting/sales_forecast_evaluation.py`): folds en orden cronológico, ausencia de fuga entre
folds, escalado dentro de cada fold, ventanas de la curva de aprendizaje, suelo de ruido, medidas de
los residuos, reglas de diagnóstico y mapeo de acciones (`data/eval/evaluation_report.md`, secciones
3–11).

Con el entorno de la raíz (pandas, numpy y scikit-learn; sin Prefect), desde la raíz:

    uv run python -m pytest tests/pipelines/test_sales_forecast_evaluation.py -W error

El dataset real (`data/raw/nexova_sales.csv`) solo se usa para comprobar la estructura (fechas de los
folds, fugas y escalado), nunca para calcular métricas de diagnóstico: eso lo hace
`scripts/diagnose_sales_forecast.py`. Los modelos de estos tests son un Random Forest pequeño o dobles.
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from sklearn.dummy import DummyRegressor
from sklearn.ensemble import RandomForestRegressor
from sklearn.model_selection import TimeSeriesSplit
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parents[2]
FORECASTING_DIR = str(ROOT / "data" / "forecasting")
if FORECASTING_DIR not in sys.path:
    sys.path.insert(0, FORECASTING_DIR)

import sales_forecast_evaluation as ev  # noqa: E402
import sales_forecasting as sf  # noqa: E402

DATASET = ROOT / "data" / "raw" / "nexova_sales.csv"


def _months(start: str, end: str) -> pd.DatetimeIndex:
    return pd.date_range(start, end, freq="MS")


def small_model() -> Pipeline:
    return Pipeline([
        ("scaler", StandardScaler()),
        ("model", RandomForestRegressor(n_estimators=10, max_depth=2, random_state=42, n_jobs=1)),
    ])


@pytest.fixture(scope="module")
def train_revenue() -> pd.Series:
    return sf.split_train_test(sf.load_sales(DATASET))[0]["revenue_usd"]


@pytest.fixture(scope="module")
def rows(train_revenue: pd.Series) -> tuple[pd.DataFrame, pd.Series]:
    return ev.training_rows(train_revenue)


@pytest.fixture(scope="module")
def folds(rows) -> list:
    return ev.calendar_folds(rows[0].index)


# --- Folds: orden cronológico ------------------------------------------------------------------


def test_ningun_indice_de_un_fold_posterior_aparece_antes_que_uno_de_un_fold_anterior(rows, folds) -> None:
    """Ningún índice de un fold posterior aparece antes que uno de un fold anterior.

    En posiciones de la matriz de entrenamiento y en meses: cada bloque de validación empieza después
    de que termine el del fold anterior; dentro de cada fold, todo el train es anterior a la
    validación; y el train de un fold posterior contiene el train y la validación del anterior
    (ventana expansiva), sin barajar nada."""
    X, _ = rows
    positions = {fold.number: (X.index.get_indexer(fold.train), X.index.get_indexer(fold.validation))
                 for fold in folds}
    assert len(folds) >= 5
    assert [fold.number for fold in folds] == list(range(1, len(folds) + 1))
    for fold in folds:
        train_pos, val_pos = positions[fold.number]
        assert (train_pos >= 0).all() and (val_pos >= 0).all()
        assert (np.diff(train_pos) == 1).all() and (np.diff(val_pos) == 1).all()
        assert train_pos.max() < val_pos.min()
        assert fold.train.max() < fold.validation.min()
    for earlier, later in zip(folds, folds[1:]):
        earlier_val = positions[earlier.number][1]
        later_val = positions[later.number][1]
        assert later_val.min() > earlier_val.max()
        assert later.validation.min() > earlier.validation.max()
        assert positions[later.number][0].min() == positions[earlier.number][0].min()
        assert earlier.train.union(earlier.validation).isin(later.train).all()


def test_the_folds_are_the_five_calendar_years_of_the_report(folds) -> None:
    """Sección 3 del reporte: 12, 24, 36, 48 y 60 filas de train desde 2018-01; validación 2019..2023."""
    assert ev.N_SPLITS >= 5 and ev.TEST_SIZE == 12 and ev.GAP == 0
    assert [len(fold.train) for fold in folds] == [12, 24, 36, 48, 60]
    for fold, year in zip(folds, range(2019, 2024)):
        assert fold.train[0] == pd.Timestamp("2018-01-01")
        assert fold.train[-1] == pd.Timestamp(f"{year - 1}-12-01")
        assert fold.validation.equals(_months(f"{year}-01-01", f"{year}-12-01"))


def test_folds_2_to_5_are_the_validation_blocks_of_the_grid(rows, folds) -> None:
    """Los folds 2–5 son los de `TimeSeriesSplit(n_splits=4, test_size=12)` del grid de la PR #41."""
    X, _ = rows
    grid = list(TimeSeriesSplit(n_splits=4, test_size=12).split(X))
    for fold, (train_pos, val_pos) in zip(folds[1:], grid):
        assert fold.train.equals(X.index[train_pos])
        assert fold.validation.equals(X.index[val_pos])


def test_calendar_folds_reject_an_unordered_or_gapped_index(rows) -> None:
    index = rows[0].index
    with pytest.raises(sf.SalesDataError):
        ev.calendar_folds(index[::-1])
    with pytest.raises(sf.SalesDataError):
        ev.calendar_folds(index.delete(30))


def test_training_rows_only_accept_training_months(train_revenue: pd.Series) -> None:
    full = sf.load_sales(DATASET)["revenue_usd"]
    with pytest.raises(sf.SalesDataError, match="train"):
        ev.training_rows(full)
    X, y = ev.training_rows(train_revenue)
    X_ref, y_ref = sf.supervised_rows(train_revenue)
    pd.testing.assert_frame_equal(X, X_ref)
    pd.testing.assert_series_equal(y, y_ref)
    assert X.index.equals(_months("2018-01-01", "2023-12-01"))


# --- Fuga entre folds y escalado ----------------------------------------------------------------


def _corrupt(revenue: pd.Series, start: pd.Timestamp, corruption: str) -> pd.Series:
    bad = revenue.copy()
    later = bad.index >= start
    if corruption == "scale":
        bad[later] = bad[later] * 1000
    elif corruption == "negative":
        bad[later] = -bad[later]
    else:
        bad[later] = np.nan
    return bad


@pytest.mark.parametrize("corruption", ["scale", "negative", "nan"])
def test_corrupting_a_validation_block_changes_nothing_in_the_training_rows_of_its_fold(
    train_revenue: pd.Series, rows, folds, corruption: str
) -> None:
    """Corromper la serie desde el primer mes de validación del fold k no cambia, en las filas de
    train de ese fold, ni `X`, ni `y`, ni el scaler ajustado, ni la predicción del modelo. Con nulos o
    signo cambiado las filas de validación desaparecen: los folds se comparan por mes."""
    X, y = rows
    for fold in folds:
        with np.errstate(invalid="ignore"):
            X_bad, y_bad = ev.training_rows(_corrupt(train_revenue, fold.validation[0], corruption))
        pd.testing.assert_frame_equal(X_bad.loc[fold.train], X.loc[fold.train])
        pd.testing.assert_series_equal(y_bad.loc[fold.train], y.loc[fold.train])

        clean = ev.fit_fold(small_model, X, y, fold)
        dirty = ev.fit_fold(small_model, X_bad, y_bad, fold)
        np.testing.assert_array_equal(dirty["scaler"].mean_, clean["scaler"].mean_)
        np.testing.assert_array_equal(dirty["scaler"].scale_, clean["scaler"].scale_)
        np.testing.assert_array_equal(dirty.predict(X.loc[fold.train]), clean.predict(X.loc[fold.train]))


@pytest.mark.parametrize("corruption", ["scale", "negative", "nan"])
def test_the_first_validation_month_only_reads_training_months(
    train_revenue: pd.Series, folds, corruption: str
) -> None:
    """Las features del primer mes de cada bloque de validación salen solo de meses de train: no
    cambian al corromper el bloque entero, incluido ese mismo mes."""
    clean = sf.build_features(train_revenue)
    for fold in folds:
        with np.errstate(invalid="ignore"):
            dirty = sf.build_features(_corrupt(train_revenue, fold.validation[0], corruption))
        pd.testing.assert_series_equal(dirty.loc[fold.validation[0]], clean.loc[fold.validation[0]])


def test_the_scaler_is_fitted_inside_each_fold_with_its_training_rows_only(rows, folds) -> None:
    X, y = rows
    models, _ = ev.cross_validate(small_model, X, y, folds)
    for fold, model in zip(folds, models):
        scaler = model["scaler"]
        assert scaler.n_samples_seen_ == len(fold.train)
        np.testing.assert_allclose(scaler.mean_, X.loc[fold.train].mean().to_numpy())


# --- Predicciones de un paso y métricas ----------------------------------------------------------


def test_cross_validation_predicts_each_fold_on_its_own_months(train_revenue: pd.Series, rows, folds) -> None:
    X, y = rows
    models, predictions = ev.cross_validate(small_model, X, y, folds)
    assert len(models) == len(folds)
    assert list(predictions.columns) == ["fold", "role", "month", "z", "z_hat"]
    for fold in folds:
        mine = predictions[predictions["fold"] == fold.number]
        assert pd.DatetimeIndex(mine.loc[mine["role"] == "train", "month"]).equals(fold.train)
        assert pd.DatetimeIndex(mine.loc[mine["role"] == "validation", "month"]).equals(fold.validation)
        np.testing.assert_array_equal(mine["z"].to_numpy(), y.loc[mine["month"]].to_numpy())


def test_usd_one_step_rebuilds_from_the_real_revenue_a_year_before(train_revenue: pd.Series) -> None:
    """`ŷ_t = y_{t-12} · exp(ẑ_t)` con `y_{t-12}` real: con el `z` verdadero sale el ingreso real."""
    z = sf.yoy_log_ratio(train_revenue).dropna()
    np.testing.assert_allclose(ev.one_step_usd(z, train_revenue).to_numpy(), train_revenue.loc[z.index].to_numpy())
    shifted = ev.one_step_usd(z + 0.01, train_revenue)
    np.testing.assert_allclose(shifted.to_numpy(), train_revenue.loc[z.index].to_numpy() * np.exp(0.01))


def test_fold_metrics_match_a_case_worked_by_hand() -> None:
    """Un fold, dos meses de validación: z 0,10 y 0,20, ẑ 0,13 y 0,16 (errores +0,03 y −0,04).
    Ingresos 110 y 220 con base 100 y 200."""
    months = _months("2020-01-01", "2020-02-01")
    revenue = pd.Series(np.nan, index=_months("2019-01-01", "2020-02-01"))
    revenue.loc["2019-01-01"], revenue.loc["2019-02-01"] = 100.0, 200.0
    revenue.loc["2020-01-01"], revenue.loc["2020-02-01"] = 100 * np.exp(0.10), 200 * np.exp(0.20)
    predictions = pd.DataFrame({"fold": 1, "role": "validation", "month": months,
                                "z": [0.10, 0.20], "z_hat": [0.13, 0.16]})
    metrics = ev.fold_metrics(predictions, revenue).set_index(["fold", "role"]).loc[(1, "validation")]

    assert metrics["n"] == 2
    assert metrics["rmse_z"] == pytest.approx(np.sqrt((0.03 ** 2 + 0.04 ** 2) / 2))
    assert metrics["mae_z"] == pytest.approx(0.035)
    assert metrics["bias_z"] == pytest.approx(-0.005)
    y_hat = np.array([100 * np.exp(0.13), 200 * np.exp(0.16)])
    y = np.array([100 * np.exp(0.10), 200 * np.exp(0.20)])
    assert metrics["rmse_usd"] == pytest.approx(np.sqrt(np.mean((y_hat - y) ** 2)))
    assert metrics["mae_usd"] == pytest.approx(np.mean(np.abs(y_hat - y)))
    assert metrics["bias_usd"] == pytest.approx(np.mean(y_hat - y))
    assert metrics["rmse_pct_of_mean"] == pytest.approx(100 * np.sqrt(np.mean((y_hat - y) ** 2)) / y.mean())
    assert metrics["bias_pct_of_mean"] == pytest.approx(100 * np.mean(y_hat - y) / y.mean())


def test_pooled_rmse_is_the_root_of_the_mean_fold_mse_and_the_summary_uses_ddof_1() -> None:
    values = [0.03, 0.04, 0.05]
    assert ev.pooled_rmse(values) == pytest.approx(np.sqrt(np.mean(np.square(values))))
    summary = ev.fold_summary(values)
    assert summary["mean"] == pytest.approx(0.04)
    assert summary["sd"] == pytest.approx(0.01)
    assert summary["cv"] == pytest.approx(0.25)
    assert (summary["min"], summary["max"], summary["n"]) == (0.03, 0.05, 3)


def test_persistence_predicts_last_months_growth(rows) -> None:
    X, y = rows
    model = ev.LagPersistence().fit(X, y)
    np.testing.assert_array_equal(model.predict(X), X["z_lag_1"].to_numpy())


def test_z_lag_24_is_causal_and_costs_twelve_rows(train_revenue: pd.Series, rows) -> None:
    X, y = rows
    X24, y24 = ev.with_z_lag_24(X, y, train_revenue)
    z = sf.yoy_log_ratio(train_revenue)
    assert X24.index.equals(_months("2019-01-01", "2023-12-01"))
    assert list(X24.columns) == [*X.columns, "z_lag_24"]
    np.testing.assert_array_equal(X24["z_lag_24"].to_numpy(), z.shift(24).loc[X24.index].to_numpy())
    pd.testing.assert_series_equal(y24, y.loc[X24.index])


# --- Curva de aprendizaje -----------------------------------------------------------------------


def test_each_learning_curve_window_is_the_n_months_right_before_its_validation_block(rows, folds) -> None:
    """A diferencia de `sklearn.learning_curve` (que se queda con las filas más antiguas), el train de
    tamaño n son los n meses inmediatamente anteriores al bloque de validación."""
    X, _ = rows
    windows = ev.learning_curve_windows(folds, ev.PANEL_SIZES + ev.EXTENSION_SIZES, X.index)
    assert windows
    for window in windows:
        fold = folds[window.fold - 1]
        assert len(window.train) == window.size
        assert window.train[-1] == fold.validation[0] - pd.DateOffset(months=1)
        assert window.train.equals(pd.date_range(end=window.train[-1], periods=window.size, freq="MS"))
        assert window.train.isin(X.index).all()
        assert window.validation.equals(fold.validation)


def test_the_learning_curve_panel_and_extension_use_the_planned_folds(rows, folds) -> None:
    """Panel principal: 12..36 meses sobre los bloques 2021, 2022 y 2023; extensión: 48 (2022 y 2023)
    y 60 (2023). Un tamaño no se usa en un fold con menos meses de train."""
    X, _ = rows
    assert ev.PANEL_SIZES == (12, 18, 24, 30, 36) and ev.PANEL_FOLDS == (3, 4, 5)
    assert ev.EXTENSION_SIZES == (48, 60)
    windows = ev.learning_curve_windows(folds, ev.PANEL_SIZES + ev.EXTENSION_SIZES, X.index)
    by_size = {size: sorted(w.fold for w in windows if w.size == size) for size in ev.PANEL_SIZES + ev.EXTENSION_SIZES}
    assert by_size == {12: [1, 2, 3, 4, 5], 18: [2, 3, 4, 5], 24: [2, 3, 4, 5], 30: [3, 4, 5],
                       36: [3, 4, 5], 48: [4, 5], 60: [5]}


def test_the_learning_curve_trains_on_the_window_and_scores_both_sides(rows, folds) -> None:
    X, y = rows
    windows = ev.learning_curve_windows(folds, (12, 24), X.index)
    curve = ev.learning_curve(DummyRegressor, X, y, windows)
    assert list(curve.columns) == ["size", "fold", "rmse_train", "rmse_val"]
    for window, row in zip(windows, curve.itertuples()):
        mean = y.loc[window.train].mean()
        assert row.rmse_train == pytest.approx(np.sqrt(np.mean((y.loc[window.train] - mean) ** 2)))
        assert row.rmse_val == pytest.approx(np.sqrt(np.mean((y.loc[window.validation] - mean) ** 2)))


def test_the_learning_curve_summary_is_mean_and_sd_over_the_chosen_folds() -> None:
    curve = pd.DataFrame({"size": [12, 12, 12, 24], "fold": [3, 4, 5, 5],
                          "rmse_train": [0.01, 0.02, 0.03, 0.04], "rmse_val": [0.05, 0.06, 0.07, 0.08]})
    summary = ev.learning_curve_summary(curve, folds=(3, 4, 5)).set_index("size")
    assert summary.loc[12, "n_folds"] == 3
    assert summary.loc[12, "mean_val"] == pytest.approx(0.06)
    assert summary.loc[12, "sd_val"] == pytest.approx(0.01)
    assert summary.loc[24, "n_folds"] == 1 and np.isnan(summary.loc[24, "sd_val"])
    assert ev.learning_curve_summary(curve, folds=(4,)).set_index("size").index.tolist() == [12]


# --- Suelo de ruido -----------------------------------------------------------------------------


def _synthetic_log_revenue(years: int, sigma: float, seed: int = 7) -> pd.Series:
    """`log y` = nivel del año (crecimiento que alterna exactamente 7 % / 1 %) + estacionalidad fija +
    pendiente fija dentro del año + ruido normal de desviación `sigma`."""
    rng = np.random.default_rng(seed)
    months = pd.date_range("1990-01-01", periods=12 * years, freq="MS")
    growth = np.where(np.arange(years) % 2 == 0, 0.07, 0.01)
    level = 13.0 + np.cumsum(growth)
    season = np.array([0.15, 0.17, 0.0, 0.01, -0.02, 0.0, 0.02, -0.2, 0.0, 0.01, -0.01, 0.0])
    year = np.arange(12 * years) // 12
    month = np.arange(12 * years) % 12
    log_y = level[year] + season[month] + 0.002 * (month - 5.5) + rng.normal(0.0, sigma, 12 * years)
    return pd.Series(np.exp(log_y), index=months)


def test_the_regression_estimator_recovers_a_known_noise_level() -> None:
    revenue = _synthetic_log_revenue(years=40, sigma=0.02)
    estimate = ev.noise_sigma_regression(revenue)
    assert estimate["sigma"] == pytest.approx(0.02, rel=0.15)
    assert estimate["dof"] == len(revenue) - estimate["rank"]
    assert ev.noise_sigma_regression(_synthetic_log_revenue(years=10, sigma=0.0))["sigma"] == pytest.approx(0.0, abs=1e-9)


def test_the_regression_design_on_the_training_months_has_26_identifiable_parameters(train_revenue: pd.Series) -> None:
    """Año (8) + pendiente dentro del año (8) + mes (11) = 27 columnas, pero la suma de las pendientes es
    una función del mes, que ya recogen el año y el mes: 26 parámetros identificables y 70 grados de
    libertad con 96 meses."""
    estimate = ev.noise_sigma_regression(train_revenue)
    assert estimate["columns"] == 27
    assert estimate["rank"] == 26
    assert estimate["dof"] == 70


def test_the_lag_24_estimator_recovers_a_known_noise_level_with_exact_alternation() -> None:
    revenue = _synthetic_log_revenue(years=40, sigma=0.02)
    estimate = ev.noise_sigma_lag24(revenue)
    assert estimate["sigma"] == pytest.approx(0.02, rel=0.15)
    assert estimate["n"] == 12 * 40 - 36
    assert ev.noise_sigma_lag24(_synthetic_log_revenue(years=10, sigma=0.0))["sigma"] == pytest.approx(0.0, abs=1e-9)


def test_the_noise_floor_is_sigma_and_sqrt2_sigma_of_the_regression_estimator() -> None:
    revenue = _synthetic_log_revenue(years=12, sigma=0.03)
    floor = ev.noise_floor(revenue)
    sigma = ev.noise_sigma_regression(revenue)["sigma"]
    assert floor["f_low"] == pytest.approx(sigma)
    assert floor["f_high"] == pytest.approx(np.sqrt(2) * sigma)
    assert floor["lag24_relative_difference"] == pytest.approx(
        ev.noise_sigma_lag24(revenue)["sigma"] / sigma - 1)
    assert floor["estimators_disagree"] == (abs(floor["lag24_relative_difference"]) > ev.ESTIMATOR_TOLERANCE)
    assert set(floor["residual_rms_by_group"]) == {"august", "jan_feb", "rest"}


def test_the_briefing_control_matches_a_numerical_integration() -> None:
    """Varianza de `log X` con `X` uniforme, en forma cerrada, contra la integral numérica."""
    for low, high in ((0.95, 1.05), (0.75, 0.85), (1.15, 1.20)):
        grid = np.linspace(low, high, 200_001)
        logs = np.log((grid[1:] + grid[:-1]) / 2)
        assert ev.log_uniform_variance(low, high) == pytest.approx(logs.var(), rel=1e-6)
    control = ev.briefing_uniform_control()
    expected = np.sqrt((9 * ev.log_uniform_variance(0.95, 1.05) + ev.log_uniform_variance(0.75, 0.85)
                        + 2 * ev.log_uniform_variance(1.15, 1.20)) / 12)
    assert control["f_low"] == pytest.approx(expected)
    assert control["f_high"] == pytest.approx(np.sqrt(2) * expected)


# --- Medidas de los residuos (sección 10) --------------------------------------------------------


def _validation_predictions(residual_of) -> tuple[pd.DataFrame, pd.Series]:
    """Cinco folds de validación (2019..2023) con `ẑ = z − residuo`, sobre un `z` sintético."""
    rng = np.random.default_rng(3)
    z = pd.Series(rng.normal(0.04, 0.03, 96), index=_months("2016-01-01", "2023-12-01"))
    months = _months("2019-01-01", "2023-12-01")
    z24 = z.shift(24).loc[months]
    residual = residual_of(z24.to_numpy(), rng)
    frame = pd.DataFrame({"fold": np.repeat(np.arange(1, 6), 12), "role": "validation", "month": months,
                          "z": z.loc[months].to_numpy(), "z_hat": z.loc[months].to_numpy() - residual})
    return frame, z


def test_a_residual_that_follows_z_24_is_a_signal() -> None:
    predictions, z = _validation_predictions(lambda z24, rng: 0.8 * (z24 - z24.mean()) + rng.normal(0, 0.005, z24.size))
    result = ev.lag24_correlation(predictions, z)
    assert result["n"] == 60
    assert result["threshold"] == pytest.approx(2 / np.sqrt(60))
    assert result["pooled_r"] > result["threshold"]
    assert result["same_sign_folds"] >= 4
    assert result["signal"] is True


def test_an_unrelated_residual_is_not_a_signal() -> None:
    predictions, z = _validation_predictions(lambda z24, rng: np.tile([0.01, -0.01], z24.size // 2))
    result = ev.lag24_correlation(predictions, z)
    assert abs(result["pooled_r"]) < result["threshold"]
    assert result["signal"] is False


def test_a_strong_pooled_correlation_without_fold_agreement_is_not_a_signal() -> None:
    """La correlación conjunta pasa el umbral, pero tiene el mismo signo en menos de 4 de 5 folds."""
    def residual(z24, rng):
        out = 0.8 * (z24 - z24.mean())
        out[12:36] *= -0.05  # folds 2 y 3: el signo se invierte, apenas
        out[36:48] *= -0.05  # fold 4
        return out

    predictions, z = _validation_predictions(residual)
    result = ev.lag24_correlation(predictions, z)
    assert abs(result["pooled_r"]) >= result["threshold"]
    assert result["same_sign_folds"] < 4
    assert result["signal"] is False


def test_validation_permutation_importance_is_zero_for_features_the_model_ignores(rows, folds) -> None:
    X, y = rows
    models = [ev.fit_fold(ev.LagPersistence, X, y, fold) for fold in folds]
    importance = ev.validation_permutation_importance(models, X, y, folds, n_repeats=3)
    assert list(importance.index) == [fold.number for fold in folds]
    assert list(importance.columns) == list(X.columns)
    assert (importance.drop(columns="z_lag_1") == 0).all().all()


def test_a_feature_is_harmful_only_with_negative_importance_in_four_of_five_folds() -> None:
    importance = pd.DataFrame({
        "harmful": [-1e-5, -2e-5, -1e-6, -3e-6, 4e-6],  # negativa en 4 de 5
        "unused": [0.0, 0.0, 0.0, 0.0, 0.0],  # no se usa: no es un problema
        "mixed": [-1e-5, -1e-5, -1e-5, 1e-5, 1e-5],  # negativa en 3 de 5
        "useful": [1e-4, 2e-4, 1e-4, 3e-4, 1e-4],
    }, index=[1, 2, 3, 4, 5])
    assert ev.harmful_features(importance) == ("harmful",)


# --- Reglas de diagnóstico (sección 9) -----------------------------------------------------------

F_LOW = 0.03
F_HIGH = np.sqrt(2) * F_LOW  # 1,2 · F_high ≈ 0,0509


@pytest.mark.parametrize(("e_val", "e_tr", "dummy", "label", "rule"), [
    (0.045, 0.035, 0.060, "bien ajustado", 3),  # cerca del suelo, G ≈ 1,29, S = 0,25
    (0.058, 0.050, 0.060, "underfitting", 1),  # S ≈ 0,03 < 0,10
    (0.060, 0.055, 0.090, "underfitting", 1),  # por encima del suelo y G ≈ 1,09 < 1,2
    (0.060, 0.035, 0.090, "overfitting", 2),  # por encima del suelo y G ≈ 1,71 ≥ 1,5
])
def test_the_first_rule_that_holds_gives_the_label(e_val, e_tr, dummy, label, rule) -> None:
    result = ev.diagnose(e_val=e_val, e_tr=e_tr, dummy=dummy, f_low=F_LOW, f_high=F_HIGH,
                         curve_delta=0.0, curve_sd=0.001)
    assert (result["label"], result["rule"]) == (label, rule)
    assert result["g"] == pytest.approx(e_val / e_tr)
    assert result["s"] == pytest.approx(1 - e_val / dummy)


def test_well_fitted_with_training_error_below_the_floor_is_noted() -> None:
    result = ev.diagnose(e_val=0.035, e_tr=0.025, dummy=0.06, f_low=F_LOW, f_high=F_HIGH,
                         curve_delta=0.0, curve_sd=0.001)
    assert (result["label"], result["rule"]) == ("bien ajustado", 3)
    assert result["memorizes_noise"] is True


@pytest.mark.parametrize(("delta", "label", "trend"), [
    (-0.004, "overfitting", "dropping"),  # la validación baja más de una desviación
    (0.0005, "underfitting", "flat"),  # cambio menor que la desviación
])
def test_the_intermediate_zone_is_decided_by_the_learning_curve(delta, label, trend) -> None:
    # E_val > 1,2 · F_high, G ≈ 1,375 (entre 1,2 y 1,5), E_tr ≥ 0,8 · F_low, S ≈ 0,39: ninguna regla 1–3.
    result = ev.diagnose(e_val=0.055, e_tr=0.04, dummy=0.09, f_low=F_LOW, f_high=F_HIGH,
                         curve_delta=delta, curve_sd=0.002)
    assert (result["label"], result["rule"], result["curve_trend"]) == (label, 4, trend)


def test_the_intermediate_zone_with_a_rising_curve_takes_the_nearest_threshold() -> None:
    # G ≈ 1,447: a un 3,5 % del 1,5 de la regla 2; la regla 3 queda a un 8 % (E_val) y la 1 a un 21 % (G).
    result = ev.diagnose(e_val=0.055, e_tr=0.038, dummy=0.09, f_low=F_LOW, f_high=F_HIGH,
                         curve_delta=0.004, curve_sd=0.002)
    assert (result["label"], result["rule"], result["curve_trend"]) == ("overfitting", 4, "rising")
    assert result["nearest_rule"] == 2


def test_the_curve_trend_compares_the_change_with_the_spread_between_folds() -> None:
    assert ev.curve_trend(-0.003, 0.002) == "dropping"
    assert ev.curve_trend(0.001, 0.002) == "flat"
    assert ev.curve_trend(-0.001, 0.002) == "flat"
    assert ev.curve_trend(0.003, 0.002) == "rising"


# --- Mapeo de acciones y aceptación (secciones 10 y 11) ------------------------------------------


@pytest.mark.parametrize(("label", "signal", "harmful", "action"), [
    ("overfitting", True, ("z_roll_std_3",), "drop_harmful_features"),
    ("overfitting", False, (), "min_samples_leaf_4"),
    ("underfitting", True, ("z_roll_std_3",), "add_z_lag_24"),
    ("underfitting", False, (), "max_depth_3"),
    ("bien ajustado", True, ("z_roll_std_3",), "add_z_lag_24"),
    ("bien ajustado", False, ("z_roll_std_3",), "drop_harmful_features"),
    ("bien ajustado", False, (), "none"),
])
def test_the_action_comes_from_the_label_and_the_measured_pattern(label, signal, harmful, action) -> None:
    assert ev.corrective_action(label, lag24_signal=signal, harmful=harmful) == action


def test_an_action_is_accepted_only_with_wins_a_mean_gain_above_its_se_and_the_expected_signature() -> None:
    base = [0.05] * 5
    variant = [0.045, 0.046, 0.044, 0.047, 0.051]  # gana en 4 de 5; mejora media 0,0034
    result = ev.action_check(base, variant, min_wins=4, signature_moved=True)
    assert result["wins"] == 4
    assert result["mean_gain"] == pytest.approx(0.0034)
    assert result["se"] == pytest.approx(np.std(np.subtract(base, variant), ddof=1) / np.sqrt(5))
    assert result["accepted"] is True
    assert ev.action_check(base, variant, min_wins=4, signature_moved=False)["accepted"] is False
    assert ev.action_check(base, variant, min_wins=5, signature_moved=True)["accepted"] is False
    noisy = [0.049, 0.0495, 0.0498, 0.0499, 0.06]  # gana en 4 de 5, pero la media no supera su error estándar
    assert ev.action_check(base, noisy, min_wins=4, signature_moved=True)["accepted"] is False


# --- Prueba de la acción, versión cruzada (aclaración 13.3 del reporte) --------------------------


def _importance_table() -> pd.DataFrame:
    return pd.DataFrame({
        "three_first": [-1e-5, -1e-5, -1e-5, 1e-5, 1e-5],  # negativa en los folds 1, 2 y 3
        "always": [-1e-5] * 5,
        "useful": [1e-4] * 5,
    }, index=[1, 2, 3, 4, 5])


def test_h_k_counts_three_of_the_other_four_folds() -> None:
    cross = ev.cross_harmful_features(_importance_table())
    assert list(cross) == [1, 2, 3, 4, 5]
    # Para los folds 1–3, los otros cuatro solo tienen dos negativas; para 4 y 5, tienen tres.
    assert cross[1] == cross[2] == cross[3] == ("always",)
    assert cross[4] == cross[5] == ("three_first", "always")
    assert ev.CROSS_MIN_FOLDS == 3


@pytest.mark.parametrize("fold", [1, 2, 3, 4, 5])
def test_h_k_never_reads_the_importance_of_fold_k_itself(fold: int) -> None:
    importance = _importance_table()
    flipped = importance.copy()
    flipped.loc[fold] = -flipped.loc[fold]  # lo que diga el propio fold k no cuenta
    assert ev.cross_harmful_features(flipped)[fold] == ev.cross_harmful_features(importance)[fold]


def test_dropping_nothing_reproduces_the_plain_cross_validation(rows, folds) -> None:
    X, y = rows
    _, plain = ev.cross_validate(small_model, X, y, folds)
    _, without = ev.cross_validate_without(small_model, X, y, folds, {fold.number: () for fold in folds})
    pd.testing.assert_frame_equal(without, plain)


def test_each_fold_is_trained_and_scored_without_its_own_columns(rows, folds) -> None:
    X, y = rows
    dropped = {fold.number: tuple(X.columns[: fold.number]) for fold in folds}  # un conjunto distinto por fold
    models, predictions = ev.cross_validate_without(small_model, X, y, folds, dropped)
    for model, fold in zip(models, folds, strict=True):
        assert list(model.feature_names_in_) == [c for c in X.columns if c not in dropped[fold.number]]
        _, alone = ev.cross_validate(small_model, X.drop(columns=list(dropped[fold.number])), y, [fold])
        pd.testing.assert_frame_equal(predictions[predictions["fold"] == fold.number].reset_index(drop=True), alone)


def test_dropping_rejects_unknown_columns_missing_folds_and_empty_models(rows, folds) -> None:
    X, y = rows
    every = {fold.number: () for fold in folds}
    with pytest.raises(ValueError, match="desconocidas"):
        ev.cross_validate_without(small_model, X, y, folds, {**every, 1: ("no_existe",)})
    with pytest.raises(ValueError, match="sin columnas a quitar"):
        ev.cross_validate_without(small_model, X, y, folds, {fold.number: () for fold in folds[1:]})
    with pytest.raises(ValueError, match="ninguna feature"):
        ev.cross_validate_without(small_model, X, y, folds, {**every, 2: tuple(X.columns)})


def test_fit_errors_are_the_pooled_validation_and_the_mean_training_rmse() -> None:
    months = _months("2020-01", "2020-04")
    predictions = pd.DataFrame({
        "fold": [1, 1, 2, 2],
        "role": ["train", "validation", "train", "validation"],
        "month": months,
        "z": [0.0, 0.0, 0.0, 0.0],
        "z_hat": [0.01, 0.03, 0.02, 0.04],
    })
    errors = ev.fit_errors(predictions)
    assert errors["e_tr"] == pytest.approx(0.015)  # media de 0,01 y 0,02
    assert errors["e_val"] == pytest.approx(np.sqrt((0.03 ** 2 + 0.04 ** 2) / 2))
    assert errors["g"] == pytest.approx(errors["e_val"] / errors["e_tr"])
    assert errors["validation_rmse_by_fold"] == pytest.approx([0.03, 0.04])
