# Carpeta `data/forecasting`

Código de los **modelos de predicción** entrenados con datos de `data/raw` (regla `.agents/rules/monorepo-structure.md`, fila `data/`). Hoy contiene uno: la predicción de ingresos mensuales de Nexova.

> _English version: [README.md](./README.md)._

## Modelo de predicción de ventas: `sales_forecasting.py`

Ticket «Modelo de predicción de ventas». Briefing: [`docs/sales-forecasting/briefing.md`](../../docs/sales-forecasting/briefing.md). Laura (CEO) quiere saber si se pueden predecir los ingresos de los próximos meses antes de comprometer presupuesto en un dashboard ejecutivo (§1). Es un estudio de viabilidad, no una herramienta desplegada.

**Estado (2026-12-02):** carga, validación, tratamiento de nulos, split, features, predicción recursiva, backtest, banda, referencias y métricas, con sus tests; scripts de entrenamiento y de evaluación, `predictions.csv`, `training_summary.json` y `metrics.json`. **La rejilla, las features y la banda quedaron fijadas en el commit 43647cf, antes de evaluar el test.** Gráfico en `data/eval/sales_forecasting/forecast_test.png` y análisis en [`docs/sales-forecasting/analysis.md`](../../docs/sales-forecasting/analysis.md).

| Pieza | Dónde |
|---|---|
| Lógica reutilizable (este módulo) | `data/forecasting/sales_forecasting.py` |
| Scripts, capas finas: entrenamiento, evaluación y gráfico (los dos últimos sin reentrenar) | `scripts/train_sales_forecast.py`, `scripts/evaluate_sales_forecast.py` y `scripts/plot_sales_forecast.py` |
| Tests (split 8/2 y ausencia de fuga) | `tests/pipelines/test_sales_forecast.py` |
| Dataset | `data/raw/nexova_sales.csv` (sintético, determinista, sin datos personales) |
| Salidas: `predictions.csv`, `training_summary.json` (diagnóstico de train), `metrics.json` y `forecast_test.png` | `data/eval/sales_forecasting/` |

### Resultados en el test (2024-01..2025-12)

**Para Finanzas:** sí, es viable. Prediciendo 24 meses seguidos sin ver ningún dato real de esos meses, el modelo se equivoca de media unos **32.600 USD al mes (3,45 %)**, y su banda de confianza contiene el ingreso real en **21 de los 24 meses**. La ventaja frente a una regla sencilla («cada mes de 2023 × el crecimiento medio de 2016–2023») es pequeña (3,45 % frente a 3,76 % de error medio) y no está contrastada estadísticamente. Lo que hace posible la predicción es la regularidad de la serie: una estacionalidad estable y un crecimiento interanual que alterna, que también aprovecha la regla sencilla.

![Predicción recursiva de 2024–2025 con su banda P10–P90 frente al real](../eval/sales_forecasting/forecast_test.png)

[`forecast_test.png`](../eval/sales_forecasting/forecast_test.png): 2022–2023 de train como contexto, real del test, predicción y banda oficial. La banda de los árboles no se dibuja (ver abajo). Las cifras vienen de [`metrics.json`](../eval/sales_forecasting/metrics.json) (modelo del commit 43647cf, sin redondear); análisis completo en [`docs/sales-forecasting/analysis.md`](../../docs/sales-forecasting/analysis.md).

| | RMSE % de la media | MAPE | MAE (USD) | Sesgo (USD / %) | K2 (R²) | Gini |
|---|---|---|---|---|---|---|
| **Modelo (RF, recursivo a 24 meses)** | **4,08** | **3,45 %** | **32.645** | −10.981 / −1,14 % | **0,794** | **0,886** |
| Referencia «repetir 2023» | 7,31 | 6,01 % | 57.329 | −51.541 / −5,37 % | 0,341 | 0,676 |
| Referencia «2023 × crecimiento medio de train» | 4,50 | 3,76 % | 35.368 | +8.381 / +0,87 % | 0,750 | 0,838 |

Frente a «2023 × crecimiento medio», el modelo gana en 7 de 8 métricas y pierde en el sesgo absoluto. **Ventaja no contrastada estadísticamente; con 24 meses, la prueba tendría poca potencia.**

#### Qué mide cada métrica

- **MSE (1.534 millones de USD²):** media de los errores al cuadrado. Castiga mucho los meses en que más se falla, pero está en USD² y no se lee como dinero.
- **RMSE en % de la media (4,08 %):** la raíz del MSE (39.165 USD) dividida por el ingreso medio del test (959.363 USD). Es un error «típico» que pesa más los meses con fallos grandes. Un «MSE en %» no tiene sentido: el MSE está en USD².
- **MAE (32.645 USD):** cuánto se equivoca de media cada mes, sin importar el signo.
- **MAPE (3,45 %):** lo mismo, en % del ingreso de cada mes.
- **Sesgo (−10.981 USD, −1,14 %):** si de media se pasa o se queda corto. El modelo se queda algo corto, lo prudente para presupuestar.
- **K2 Score (0,794):** **suposición**: se toma como el R², la parte de la variación del ingreso de un mes a otro que explica la predicción. El ticket dice «K2 Score», que no es una métrica estándar; pendiente de confirmar con el tech lead.
- **Gini normalizado (0,886):** si la predicción ordena los meses de mayor a menor como el real (1 = orden perfecto, −1 = al revés). Dice si detecta los meses flojos, como agosto, aunque falle el nivel.
- **PSI:** si los datos del test se parecen a los de train (ver abajo).

**Por qué un MSE bajo no basta:**

- Está en USD²: no se compara con un presupuesto.
- No distingue sesgo de dispersión: un modelo que siempre se queda corto y otro que acierta de media pero oscila pueden dar el mismo MSE. Por eso el sesgo va aparte.
- No revela memorización: un MSE bajo en train puede ser ruido aprendido. Hay que comparar train, CV y test. Aquí, el RMSE de `z` es 0,0337 dentro de muestra, 0,0450 en CV y 0,0416 en el test recursivo: train un 25 % por debajo de CV y el test al nivel de CV, sin señal fuerte de memorización.
- No dice si se ordenan bien los meses flojos: eso lo mide el Gini.

#### PSI

- **`revenue_usd`, train frente a test: 5,52.** Lo dominan la tendencia (el test está por encima de casi todo train) y el ε de los bins vacíos: 6 de los 10 bins de train quedan vacíos en el test y cada uno suma ≈ 0,69 (≈ 4,1 en total). No mide un cambio de comportamiento; por eso el target es `z`.
- **`z`, train frente a test: 0,356.** Es el relevante. Sin ningún cambio real, 24 meses frente a 84 dan de media 0,817 (10.000 remuestreos de train, `random_state=42`): el observado queda en el **percentil 32** de esa referencia. Sin cambio en el crecimiento. Los umbrales habituales (0,1 y 0,25) no sirven con 24 puntos: el 99 % de las muestras sin cambio ya supera 0,1.
- **Por línea de negocio: no se puede calcular.** El CSV solo trae filas `consolidated`; en `metrics.json` va como `null` con el motivo.

#### Cobertura de la banda

La banda oficial P10–P90 (80 % nominal) contiene el real en **21 de 24 meses (87,5 %)**. Con 24 meses es lo esperable: si la banda cubriera exactamente el 80 %, saldrían 21 o más meses dentro en el 26 % de los casos. Fuera quedan 2024-10 (por debajo) y 2025-08 y 2025-11 (por encima). La banda de los árboles cubre solo **15 de 24 (62,5 %)**: se queda estrecha, porque los árboles de un bosque están correlacionados, y por eso no es la oficial ni va en el gráfico.

### Entorno

El proyecto de uv de la **raíz** (`pyproject.toml` + `uv.lock`): pandas, numpy, scikit-learn, matplotlib y, solo en desarrollo, pytest. No es el entorno de `data/pipelines` (Prefect) ni el de `services/api`. Dependencias solo con uv, nunca con pip.

```bash
uv sync                                                        # crea o actualiza .venv en la raíz
uv run python -m pytest tests/pipelines/test_sales_forecast.py # desde la raíz
uv run python scripts/train_sales_forecast.py                  # entrena y escribe predictions.csv y training_summary.json
uv run python scripts/evaluate_sales_forecast.py               # mide el test y escribe metrics.json
uv run python scripts/plot_sales_forecast.py                   # dibuja forecast_test.png desde predictions.csv y metrics.json
```

El gráfico es reproducible (backend Agg y PNG sin metadatos variables: dos ejecuciones dan el mismo archivo). La evaluación no reentrena: lee `predictions.csv` y se niega si no es el del commit 43647cf (SHA-256 con los finales de línea normalizados a LF).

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

## Evaluación técnica del ajuste: `sales_forecast_evaluation.py`

Ticket «Evaluación técnica del modelo de predicción de ventas» (rama `feature/regression-model-eval`). Responde si el modelo congelado en `43647cf` tiene underfitting, overfitting o está bien ajustado, cómo de estable es al cambiar la porción de train y qué acción correctiva tomar. **Solo con train (2018-01..2023-12): el test no se lee.** No cambia nada del modelo. Reporte, criterios (escritos antes de calcular) y decisiones posteriores: [`data/eval/evaluation_report.md`](../eval/evaluation_report.md).

**Resultado:** overfitting leve de varianza, concentrado en entrenamientos cortos (con 48–60 meses, el error de train está en el suelo de ruido y el de validación dentro del 20 % del suelo); la acción del mapeo (quitar 4 features) no mejora la validación y el modelo no se cambia. Recomendación: la curva de aprendizaje se aplana a partir de 24 meses; se recomienda un mínimo prudente de 36 meses de historia para entrenar o reentrenar.

![Curva de aprendizaje: RMSE de z en train y validación según los meses de entrenamiento](../eval/sales_forecasting/learning_curve.png)

| Pieza | Dónde |
|---|---|
| Lógica pura: folds por año natural (`TimeSeriesSplit(5, test_size=12)`), validación cruzada de un paso, curva de aprendizaje con ventanas inmediatamente anteriores a la validación, suelo de ruido, referencias (Dummy y persistencia), medidas de los residuos, reglas de diagnóstico y prueba de la acción (versión circular y cruzada). Recibe una función que crea el modelo sin ajustar | `data/forecasting/sales_forecast_evaluation.py` |
| Script, capa fina: comprueba que reproduce los folds 2–5 del grid antes de calcular, y escribe el JSON y la curva | `scripts/diagnose_sales_forecast.py` |
| Tests (orden cronológico de los folds, fuga, escalado dentro del fold, ventanas de la curva, suelo con una serie sintética, reglas, versión cruzada de la acción) | `tests/pipelines/test_sales_forecast_evaluation.py` (59) |
| Salidas: `fit_diagnosis.json` (sin redondear) y `learning_curve.png` | `data/eval/sales_forecasting/` |
| CI: los dos archivos de tests en Linux, en cada push a la rama y en las PR a `main` que tocan el modelo | `.github/workflows/sales-forecast-tests.yml` |

```bash
uv run python -m pytest tests/pipelines/test_sales_forecast.py tests/pipelines/test_sales_forecast_evaluation.py -W error  # 112 tests
uv run python scripts/diagnose_sales_forecast.py  # ≈ 1,5 min; fit_diagnosis.json y learning_curve.png
```

Dos ejecuciones del script dan los dos archivos idénticos byte a byte (`n_jobs=1`, semillas fijas, PNG sin metadatos variables).
