"""Entrena el modelo de predicción de ventas de Nexova y escribe la predicción de 2024-01..2025-12
con su banda en `data/eval/sales_forecasting/predictions.csv`, y el diagnóstico del ajuste (solo
train) en `training_summary.json`, que lee `scripts/evaluate_sales_forecast.py`.

Capa fina sobre `data/forecasting/sales_forecasting.py` (carga, split, features, recursión, backtest
y banda); aquí solo se elige y se ajusta el modelo, y se escribe la salida. Briefing:
`docs/sales-forecasting/briefing.md`. Desde la raíz, con el entorno de la raíz:

    uv run python scripts/train_sales_forecast.py

**Este script no lee los valores reales del test** (2024-01..2025-12): ni para ajustar, ni para la
banda, ni para medir. Las métricas sobre el test son un paso aparte
(`scripts/evaluate_sales_forecast.py`), sobre el modelo congelado en el commit 43647cf.

Por qué Random Forest y no XGBoost (decisión del plan, aprobada por el usuario):

- Datos: 72 filas de entrenamiento y 14 features. El bagging de un Random Forest promedia muchos
  árboles profundos y sobreajusta poco con tan pocas filas; el boosting de XGBoost ajusta los
  residuos en cadena y con 72 filas es más fácil que memorice el ruido.
- Ajuste: el RF funciona razonablemente con sus valores por defecto y aquí se ajustan 3
  hiperparámetros con una rejilla pequeña (`PARAM_GRID`; el script imprime cuántas combinaciones
  prueba, con `len(cv_results_)`). XGBoost necesita `learning_rate`, `n_estimators`,
  profundidad, `subsample` y regularización, imposibles de ajustar con fiabilidad con 4 particiones
  temporales.
- Explicabilidad: los dos admiten importancia por permutación; el RF además da la predicción de cada
  árbol, que sirve para la banda de comparación.
- Extrapolación: ninguno de los dos predice fuera del rango de train; lo resuelve el target
  (crecimiento interanual en log), no el algoritmo.
- Dependencias: scikit-learn ya hace falta (`StandardScaler`, `Pipeline`, `TimeSeriesSplit`);
  XGBoost sería un paquete más, y el usuario no lo autorizó.

Rejilla: el primer óptimo (max_depth=3) estaba en el extremo de la rejilla; se amplió antes de
evaluar el test. Las diferencias de RMSE entre profundidades quedan dentro de la variación entre
folds.

Sesgo observado en train: el script imprime la mediana y la media del residuo `log(y/ŷ)` del
backtest por grupo de horizonte. Positivas quieren decir que el modelo tiende a quedarse corto, y
la banda sale asimétrica (más ancha por arriba). No se corrige: queda fijado como decisión antes del
test.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.dummy import DummyRegressor
from sklearn.ensemble import RandomForestRegressor
from sklearn.inspection import permutation_importance
from sklearn.model_selection import GridSearchCV, TimeSeriesSplit, cross_val_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "data" / "forecasting"))

import sales_forecasting as sf  # noqa: E402

DATASET = ROOT / "data" / "raw" / "nexova_sales.csv"
OUTPUT_DIR = ROOT / "data" / "eval" / "sales_forecasting"

RANDOM_STATE = 42
N_ESTIMATORS = 500
# n_jobs=1 en todo: con hilos, el RF suma las predicciones de sus árboles en un orden que puede
# variar entre ejecuciones y el último decimal deja de ser reproducible.
N_JOBS = 1
PARAM_GRID = {
    "model__max_depth": [1, 2, 3, 5, None],
    "model__min_samples_leaf": [2, 4, 8],
    "model__max_features": [1.0, 0.5, "sqrt"],
}
CV = TimeSeriesSplit(n_splits=4, test_size=12)  # entrena con 24, 36, 48 y 60 filas; valida con las 12 siguientes
PERMUTATION_REPEATS = 30


def make_pipeline() -> Pipeline:
    """`StandardScaler` + Random Forest. El escalado no cambia un árbol (lo comprueba `main`); está
    porque lo exige el ticket, dentro del `Pipeline` para que se ajuste solo con las filas de train
    de cada ajuste."""
    return Pipeline([
        ("scaler", StandardScaler()),
        ("model", RandomForestRegressor(n_estimators=N_ESTIMATORS, random_state=RANDOM_STATE, n_jobs=N_JOBS)),
    ])


def _write_predictions(forecast: pd.Series, band: pd.DataFrame, trees: pd.DataFrame) -> Path:
    limits = sf.apply_band(forecast, band)
    horizons = np.arange(1, len(forecast) + 1)
    table = pd.DataFrame({
        "month": forecast.index.strftime("%Y-%m-%d"),
        "horizon": horizons,
        "forecast_usd": forecast.to_numpy().round(2),
        "band_low_usd": limits["low"].to_numpy().round(2),
        "band_high_usd": limits["high"].to_numpy().round(2),
        "band_q_low_log": band.loc[horizons, "q_low"].to_numpy().round(6),
        "band_q_high_log": band.loc[horizons, "q_high"].to_numpy().round(6),
        "trees_low_usd": trees["low"].to_numpy().round(2),
        "trees_high_usd": trees["high"].to_numpy().round(2),
    })
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUTPUT_DIR / "predictions.csv"
    table.to_csv(path, index=False, lineterminator="\n")
    return path


def _write_training_summary(summary: dict) -> Path:
    """Diagnóstico del ajuste, sin redondear: todo sale de train. La evaluación lo usa para la
    comprobación de memorización (RMSE de z dentro de muestra y en CV frente al del test)."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUTPUT_DIR / "training_summary.json"
    path.write_text(json.dumps(summary, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
                    encoding="utf-8", newline="\n")
    return path


def main() -> int:
    frame, missing = sf.load_sales_with_report(DATASET)
    train, _ = sf.split_train_test(frame)  # el test no se usa en este script
    history = train["revenue_usd"]  # solo train: la recursión no puede ver otra cosa
    X_train, y_train = sf.training_data(frame)
    print(f"Datos: {len(train)} meses de train, {len(X_train)} filas de entrenamiento "
          f"({X_train.index[0]:%Y-%m}..{X_train.index[-1]:%Y-%m}); nulos: {missing}")

    # 1. Hiperparámetros: GridSearchCV con validación temporal, solo sobre las 72 filas.
    search = GridSearchCV(make_pipeline(), PARAM_GRID, cv=CV, scoring="neg_mean_squared_error",
                          refit=True, n_jobs=N_JOBS)
    search.fit(X_train, y_train)
    model = search.best_estimator_
    best = search.best_index_
    fold_rmse = [float(np.sqrt(-search.cv_results_[f"split{i}_test_score"][best])) for i in range(CV.n_splits)]
    dummy_rmse = np.sqrt(-cross_val_score(DummyRegressor(), X_train, y_train, cv=CV, scoring="neg_mean_squared_error"))
    print("\n1. Hiperparámetros (GridSearchCV, TimeSeriesSplit(n_splits=4, test_size=12), solo train)")
    print(f"   elegidos: {search.best_params_}")
    print(f"   RMSE de z en CV: {np.sqrt(-search.best_score_):.4f} (raíz del MSE medio de los 4 folds); "
          f"por fold: {', '.join(f'{value:.4f}' for value in fold_rmse)}")
    print(f"   referencia en CV (media de z del fold, DummyRegressor): {np.sqrt(np.mean(dummy_rmse ** 2)):.4f}; "
          f"por fold: {', '.join(f'{value:.4f}' for value in dummy_rmse)}")
    ranking = pd.DataFrame(search.cv_results_).sort_values("rank_test_score")
    print(f"   rango de RMSE en la rejilla ({len(search.cv_results_['params'])} combinaciones): "
          f"{np.sqrt(-ranking['mean_test_score'].max()):.4f}..{np.sqrt(-ranking['mean_test_score'].min()):.4f}")
    fold_columns = [f"split{i}_test_score" for i in range(CV.n_splits)]
    print("   mejor combinación por profundidad: RMSE de z en CV (desviación del RMSE entre folds)")
    # `None` (sin límite) llega como nulo y `groupby` descartaría ese grupo: se nombra a mano.
    depths = ranking["param_model__max_depth"].map(lambda value: "None" if pd.isna(value) else str(value))
    for depth, rows in ranking.groupby(depths, sort=False):
        top = rows.iloc[0]  # `ranking` ya está ordenado: la primera fila es la mejor de esa profundidad
        folds = np.sqrt(-top[fold_columns].to_numpy(dtype=float))
        print(f"   max_depth={depth:<5} {np.sqrt(-top['mean_test_score']):.4f} ({folds.std(ddof=1):.4f})")

    # 2. Importancia por permutación, en train (dentro de muestra).
    importance = permutation_importance(model, X_train, y_train, n_repeats=PERMUTATION_REPEATS,
                                        random_state=RANDOM_STATE, scoring="neg_mean_squared_error", n_jobs=N_JOBS)
    order = np.argsort(importance.importances_mean)[::-1]
    print(f"\n2. Importancia por permutación (aumento del MSE de z, {PERMUTATION_REPEATS} repeticiones, en train)")
    for index in order:
        print(f"   {X_train.columns[index]:<16} {importance.importances_mean[index]:.6f} "
              f"± {importance.importances_std[index]:.6f}")

    # 3. Con y sin escalado: mismo bosque, mismos hiperparámetros, mismas filas.
    params = {key.removeprefix("model__"): value for key, value in search.best_params_.items()}
    unscaled = RandomForestRegressor(n_estimators=N_ESTIMATORS, random_state=RANDOM_STATE, n_jobs=N_JOBS,
                                     **params).fit(X_train, y_train)
    forecast = sf.recursive_forecast(model, history, sf.TEST_START, sf.HORIZON)
    forecast_unscaled = sf.recursive_forecast(unscaled, history, sf.TEST_START, sf.HORIZON)
    print("\n3. Con y sin StandardScaler")
    print(f"   máx. |diferencia| en z sobre las 72 filas de train: "
          f"{np.max(np.abs(model.predict(X_train) - unscaled.predict(X_train))):.3e}")
    print(f"   máx. |diferencia| en la predicción recursiva 2024-01..2025-12: "
          f"{np.max(np.abs(forecast.to_numpy() - forecast_unscaled.to_numpy())):.3e} USD")

    # 4. Banda oficial (residuos del backtest sobre train) y banda de comparación (árboles).
    residuals = sf.backtest_residuals(lambda: clone(model), history)
    band = sf.prediction_band(residuals)
    trees = sf.ensemble_band(sf.tree_models(model), history, sf.TEST_START, sf.HORIZON)
    path = _write_predictions(forecast, band, trees)
    in_sample_rmse = float(np.sqrt(np.mean((model.predict(X_train) - y_train.to_numpy()) ** 2)))
    summary_path = _write_training_summary({
        "description": "Diagnóstico del ajuste del modelo de predicción de ventas; todo calculado solo con train.",
        "random_state": RANDOM_STATE,
        "n_estimators": N_ESTIMATORS,
        "train_rows": len(X_train),
        "train_rows_first_month": f"{X_train.index[0]:%Y-%m}",
        "train_rows_last_month": f"{X_train.index[-1]:%Y-%m}",
        "grid_combinations": len(search.cv_results_["params"]),
        "best_params": {key.removeprefix("model__"): value for key, value in search.best_params_.items()},
        "cv": "TimeSeriesSplit(n_splits=4, test_size=12) sobre las filas de entrenamiento; "
              "RMSE = raíz del MSE medio de los folds",
        "rmse_z_in_sample_train": in_sample_rmse,
        "rmse_z_cv_train": float(np.sqrt(-search.best_score_)),
        "rmse_z_cv_train_folds": fold_rmse,
        "rmse_z_cv_train_mean_baseline": float(np.sqrt(np.mean(dummy_rmse ** 2))),
    })

    print(f"\n4. Banda P10–P90 (backtest walk-forward sobre train: {residuals['origin'].nunique()} orígenes "
          f"{sf.BACKTEST_FIRST_ORIGIN:%Y-%m}..{sf.BACKTEST_LAST_ORIGIN:%Y-%m}, {len(residuals)} residuos)")
    for group, rows in band.groupby("group", sort=False):
        first = rows.iloc[0]
        print(f"   h {group:>5}: n={first['n_residuals']:>3}  cuantiles del grupo "
              f"[{np.expm1(first['q_low_raw']):+.2%}, {np.expm1(first['q_high_raw']):+.2%}]  "
              f"aplicada [{np.expm1(rows['q_low'].min()):+.2%}, {np.expm1(rows['q_high'].max()):+.2%}]")
    print("\n5. Sesgo del backtest (residuo log(y/ŷ) por grupo de horizonte; > 0 = el modelo se queda corto)")
    for first, last in sf.HORIZON_GROUPS:
        group = residuals.loc[residuals["horizon"].between(first, last), "residual"]
        print(f"   h {f'{first}-{last}':>5}: n={len(group):>3}  mediana {group.median():+.4f} "
              f"({np.expm1(group.median()):+.2%})  media {group.mean():+.4f} ({np.expm1(group.mean()):+.2%})")
    print(f"\nEscrito: {path.relative_to(ROOT).as_posix()} ({len(forecast)} meses: predicción, banda oficial "
          "en USD y en log, banda de los árboles)")
    print(f"Escrito: {summary_path.relative_to(ROOT).as_posix()} (RMSE de z en train: dentro de muestra "
          f"{in_sample_rmse:.4f}, en CV {np.sqrt(-search.best_score_):.4f})")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # la consola de Windows (cp1252) rompe las tildes
    sys.exit(main())
