# Carpeta `data/forecasting`

Código de los **modelos de predicción** entrenados con datos de `data/raw` (regla `.agents/rules/monorepo-structure.md`, fila `data/`). Hoy contiene uno: la predicción de ingresos mensuales de Nexova.

> _English version: [README.md](./README.md)._

## Modelo de predicción de ventas: `sales_forecasting.py`

Ticket «Modelo de predicción de ventas». Briefing: [`docs/sales-forecasting/briefing.md`](../../docs/sales-forecasting/briefing.md). Laura (CEO) quiere saber si se pueden predecir los ingresos de los próximos meses antes de comprometer presupuesto en un dashboard ejecutivo (§1). Es un estudio de viabilidad, no una herramienta desplegada.

**Estado (2026-12-02):** carga, validación, tratamiento de nulos, split, features, predicción recursiva, backtest, banda, referencias y métricas, con sus tests; scripts de entrenamiento y de evaluación, `predictions.csv`, `training_summary.json` y `metrics.json`. **La rejilla, las features y la banda quedaron fijadas en el commit 43647cf, antes de evaluar el test.** Pendiente: gráfico y análisis (`docs/sales-forecasting/analysis.md`).

| Pieza | Dónde |
|---|---|
| Lógica reutilizable (este módulo) | `data/forecasting/sales_forecasting.py` |
| Scripts, capas finas: entrenamiento y evaluación (sin reentrenar) | `scripts/train_sales_forecast.py` y `scripts/evaluate_sales_forecast.py` |
| Tests (split 8/2 y ausencia de fuga) | `tests/pipelines/test_sales_forecast.py` |
| Dataset | `data/raw/nexova_sales.csv` (sintético, determinista, sin datos personales) |
| Salidas: `predictions.csv`, `training_summary.json` (diagnóstico de train) y `metrics.json` (hechos); gráfico (pendiente) | `data/eval/sales_forecasting/` |

### Entorno

El proyecto de uv de la **raíz** (`pyproject.toml` + `uv.lock`): pandas, numpy, scikit-learn, matplotlib y, solo en desarrollo, pytest. No es el entorno de `data/pipelines` (Prefect) ni el de `services/api`. Dependencias solo con uv, nunca con pip.

```bash
uv sync                                                        # crea o actualiza .venv en la raíz
uv run python -m pytest tests/pipelines/test_sales_forecast.py # desde la raíz
uv run python scripts/train_sales_forecast.py                  # entrena y escribe predictions.csv y training_summary.json
uv run python scripts/evaluate_sales_forecast.py               # mide el test y escribe metrics.json
```

La evaluación no reentrena: lee `predictions.csv` y se niega si no es el del commit 43647cf (SHA-256 con los finales de línea normalizados a LF).

`python -m pytest`, porque el Control de aplicaciones de Windows puede bloquear `pytest.exe`. `uv run pytest tests/pipelines/` también funciona: el `conftest.py` de esa carpeta no recoge `test_pipeline.py` sin Prefect, y lo dice en la cabecera.

### Por qué aquí y no en `data/process`

`data/process` es solo librería estándar (fila de `AGENTS.md` §4), entra en la imagen `nexova-pipeline` (`COPY process` y `PYTHONPATH` en `data/Dockerfile`) y lo recorre `services/job_runner/tests/test_architecture.py`, que prohíbe leer CSV (`read_csv`). Esta carpeta no entra en ninguna imagen ni la recorre ningún test de otro subproyecto.

### Qué hace el módulo

- **`load_sales(path)`:** lee el CSV y devuelve las 120 filas `consolidated` con índice mensual y las columnas `revenue_usd`, `active_contracts` y `avg_contract_value_usd`, sin cambiar ningún valor. Falla (`SalesDataError`) si falta una columna, hay una línea de negocio fuera de las cuatro del briefing, no hay filas `consolidated`, hay un nulo de los que no se admiten (ver «Tratamiento de nulos»), un mes mal formado, repetido, ausente o fuera de 2016-01..2025-12, o un ingreso ≤ 0 (briefing §5). `load_sales_with_report(path)` devuelve además el informe de nulos.
- **`split_train_test(frame)`:** por fecha, sin barajar. Train 2016-01..2023-12 (96 meses) y test 2024-01..2025-12 (24). Solo admite la serie completa y ordenada.
- **Target `yoy_log_ratio`:** `z_t = log(y_t / y_{t-12})`. Los árboles no predicen por encima del máximo de train (1.077.508,59 USD) y dos meses del test lo superan; `z` es estacionario y queda dentro del rango de train. La predicción se reconstruye con `ŷ_t = y_{t-12} · exp(ẑ_t)`.
- **`build_features(revenue)`:** solo meses anteriores a `t` o calendario de `t`: `z_lag_{1,2,3,12}`, media y desviación de `z_{t-w}..z_{t-1}` con w = 3, 6 y 12, `month_sin`/`month_cos`, `is_august` e `is_jan_feb`.
- **`training_data(frame)`:** `X_train` e `y_train` solo con meses de train y solo filas completas.
- **`fit_scaler(X)`:** `StandardScaler` ajustado solo con `X_train`. A un árbol no le cambia el resultado (una transformación afín creciente conserva el orden de cada feature); se usa porque lo exige el ticket.
- **`recursive_forecast(model, history, start, horizon)`:** predice mes a mes desde `start`. Descarta de `history` todo lo que hay desde `start` en adelante y calcula las features de cada mes con los 24 meses anteriores, reales hasta 2023-12 o ya predichos, nunca con valores reales del test.
- **`backtest_residuals(make_model, revenue)`:** walk-forward solo sobre train. 25 orígenes mensuales (2020-12..2022-12); en cada uno reentrena con los meses hasta el origen, predice de forma recursiva hasta 2023-12 y guarda el residuo `log(y/ŷ)` por horizonte (522 residuos). Falla si la serie pasa de 2023-12.
- **`prediction_band(residuals)`:** banda oficial, P10–P90 de los residuos por grupo de horizonte (1–6, 7–12, 13–18, 19–24), que nunca se estrecha al alargar el horizonte. `apply_band` la lleva a USD.
- **`tree_models` y `ensemble_band`:** banda de comparación, P10–P90 de las trayectorias recursivas de cada árbol del bosque. No es la oficial: los árboles de un bosque están correlacionados y su dispersión no recoge todo el error de la recursión.

### Tratamiento de nulos

`handle_missing` aplica la política de `MISSING_POLICY`, que `load_sales` llama antes de filtrar, y devuelve el recuento por columna. **Nunca se imputa ni se borra una fila.** En el dataset actual el recuento es 0 en todas las columnas.

| Columna | Si hay un nulo | Por qué |
|---|---|---|
| `month` | La carga falla | Sin mes no hay serie |
| `business_line` | La carga falla | Sin línea no se sabe si la fila es `consolidated` |
| `revenue_usd` | La carga falla | Es el target: imputarlo inventaría un mes y su estacionalidad, y el briefing (§5) exige los 120 meses |
| `active_contracts` | Se informa del recuento y se sigue | No es feature (fuga, ver abajo): solo se valida y se documenta |
| `avg_contract_value_usd` | Se informa del recuento y se sigue | Ídem |

`month` y `business_line` se cuentan en todo el CSV; el resto, en las filas `consolidated`.

### Decisiones y su coste

- **Fuga:** en el dataset, `revenue_usd ≈ active_contracts × avg_contract_value_usd` del mismo mes (error relativo máximo 0,30 %, mediana 0,14 %). Esas dos columnas son el target factorizado y en una predicción a 24 meses no se conocen. **No son features, ni con retardo:** con retardo solo servirían para el primer mes y sus retardos ya están en los del ingreso. Se cargan solo para validarlas.
- **Calentamiento de 24 meses:** `z` necesita 12 meses y `z_lag_12` y la ventana de 12, otros 12. La matriz de entrenamiento tiene **72 filas (2018-01..2023-12)**, no 96. Coste aceptado (decisión del usuario, 2026-12-01): a cambio, `z_lag_12` recoge la alternancia anual del crecimiento (briefing §4) sin codificarla a mano.
- **Rejilla:** `max_depth` [1, 2, 3, 5, None] × `min_samples_leaf` [2, 4, 8] × `max_features` [1.0, 0.5, `"sqrt"`] (45 combinaciones), con `TimeSeriesSplit(n_splits=4, test_size=12)` sobre las 72 filas. El primer óptimo (max_depth=3) estaba en el extremo de la rejilla; se amplió antes de evaluar el test. Las diferencias de RMSE entre profundidades quedan dentro de la variación entre folds. Óptimo con la rejilla ampliada: `max_depth=2`, `max_features=1.0`, `min_samples_leaf=2` (RMSE de `z` en CV 0,0450, frente a 0,0566 de la media del fold).
- **Sesgo observado en train (no se corrige):** en el backtest, la mediana del residuo `log(y/ŷ)` es casi 0 en los cuatro grupos (de −0,15 % a +0,11 %); la media es +0,78 % en h 1–6 y queda entre −0,14 % y +0,14 % en el resto. La banda de h 1–6 es asimétrica (−4,07 % / +6,13 %) porque hay una cola por arriba: algunos meses el real supera bastante a la predicción, aunque la mediana no se desplaza. Queda fijado como decisión antes del test; el script imprime la mediana y la media por grupo.
- **`n_jobs=1` en todo:** con hilos, el bosque suma las predicciones de sus árboles en un orden que puede variar y el último decimal deja de ser reproducible. Dos ejecuciones del script dan `predictions.csv` idéntico byte a byte.
- **Sin ajustar después de ver el test:** features, rejilla y banda se fijan con train. Cualquier cambio posterior se propone antes y queda documentado como posterior.

### Cómo se prueba la ausencia de fuga

`tests/pipelines/test_sales_forecast.py` (53 tests): cambiar los ingresos desde un mes `t` en adelante no cambia ninguna feature hasta `t`; corromper el test (×1000, nulos o signo cambiado) no cambia `X_train`, `y_train` ni el escalado, que ve 72 filas; ninguna feature es una columna del CSV. Los tres tests de fuga se comprobaron contra mutantes con fuga (ventana sin desplazar, `active_contracts` como feature, features y escalado con toda la serie): los tres hacen fallar la suite.

Para el modelo, con un bosque pequeño y fijo: corromper el test (×1000 o nulos) no cambia ni la predicción recursiva ni las dos bandas; la predicción no lee ningún valor real posterior a 2023-12; el backtest solo usa meses de train; la banda no se estrecha con el horizonte; dos ejecuciones dan predicciones idénticas. Mutantes: una recursión que lee el valor real del test hace fallar 5 tests, y una banda sin el ajuste monótono hace fallar el de la banda.

Para las métricas, casos calculados a mano (MSE, RMSE, MAE, MAPE, sesgo, R², Gini normalizado y PSI), Gini 1 con el orden perfecto y −1 con el inverso, desempate del Gini por fecha sea cual sea el orden de las filas, PSI 0 de una distribución consigo misma y bins abiertos por los extremos; las referencias no cambian al corromper el test. Mutantes: invertir el desempate del Gini y cambiar el ε de los bins vacíos del PSI hacen fallar un test cada uno.
