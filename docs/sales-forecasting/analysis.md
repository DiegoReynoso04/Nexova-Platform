# Modelo de predicción de ventas: análisis, decisiones y resultados

Ticket «Modelo de predicción de ventas». Briefing: [`briefing.md`](./briefing.md). Código y uso: [`data/forecasting/README.es.md`](../../data/forecasting/README.es.md). Rama `feature/sales-forecast-model`.

**Pregunta del briefing (§1):** ¿se pueden predecir los ingresos de los próximos meses con la fiabilidad suficiente para justificar un dashboard ejecutivo? Es un estudio de viabilidad, no una herramienta desplegada.

**Respuesta corta:** sí. Prediciendo 24 meses seguidos (2024-01..2025-12) sin ver ningún dato real de esos meses, el error medio es de **32.645 USD/mes (MAPE 3,45 %)** y la banda P10–P90 contiene el real en **21 de 24 meses**. La ventaja frente a la regla sencilla «2023 × crecimiento medio de train» es pequeña (MAPE 3,45 % frente a 3,76 %) y **no está contrastada estadísticamente**. Lo que hace posible la predicción es la regularidad de la serie.

**Evaluación técnica del ajuste** (ticket posterior, rama `feature/regression-model-eval`, solo con train): [`data/eval/evaluation_report.md`](../../data/eval/evaluation_report.md). Diagnóstico: overfitting leve de varianza, concentrado en entrenamientos cortos; con 48–60 meses de train el modelo está en la frontera de bien ajustado, y la acción correctiva del mapeo (quitar 4 features) no mejora la validación, así que el modelo congelado en `43647cf` no cambia. Recomendación: la curva de aprendizaje se aplana a partir de 24 meses; se recomienda un mínimo prudente de 36 meses de historia para entrenar o reentrenar.

## 1. Cronología y congelación

| Commit | Qué fija |
|---|---|
| `8f55574` | El dataset `data/raw/nexova_sales.csv` (valores comprobados fila a fila contra la copia de trabajo) |
| `a18846f` | El proyecto uv de la raíz (`pyproject.toml` + `uv.lock`) |
| `9674781` | `tests/pipelines/conftest.py` con dos entornos, `AGENTS.md` y la regla de carpetas |
| `df36cae` | Carga, validación, nulos, split y features, con sus tests |
| **`43647cf`** | **Modelo congelado:** rejilla, features, target y banda, fijados antes de evaluar el test |
| `f3921c9` | Primera y única evaluación del test (`metrics.json`) |

Antes de `43647cf` ningún script leyó los valores reales del test. Después, no se ha cambiado nada del modelo: la evaluación y el gráfico leen `predictions.csv` y se niegan si no es el congelado (SHA-256 con los finales de línea normalizados a LF). El único cambio en `scripts/train_sales_forecast.py` posterior a `43647cf` es de salida: escribe además `training_summary.json` (RMSE de `z` en train), y `predictions.csv` quedó byte a byte igual.

## 2. Decisiones

**S1. Ubicación: `data/forecasting/` y un proyecto uv en la raíz.** `data/process` es solo librería estándar, entra en la imagen `nexova-pipeline` y lo recorre `services/job_runner/tests/test_architecture.py`, que prohíbe leer CSV. El modelo necesita pandas, numpy, scikit-learn y matplotlib (autorizadas por el usuario el 2026-12-01; XGBoost no), así que vive en `data/forecasting/` con su entorno en el `pyproject.toml` de la raíz (proyecto virtual, `package = false`, sin workspace). No interfiere con los de `data/pipelines` ni `services/api`: `uv lock --check` pasa en los dos y sus locks no cambian. Los scripts son capas finas en `scripts/` y las salidas van a `data/eval/sales_forecasting/`.

**S2. `tests/pipelines/conftest.py` con dos entornos.** `test_pipeline.py` necesita Prefect (entorno de `data/pipelines`) y `test_sales_forecast.py` necesita pandas, numpy y scikit-learn (entorno de la raíz). El `conftest.py` detecta qué hay con `importlib.util.find_spec` y deja fuera de la recogida (`collect_ignore`) el archivo cuyo entorno falta, avisándolo en la cabecera de pytest («no se recoge al pedir la carpeta: …»). Nombrado a mano, el archivo sin su entorno falla al importar, como antes.

**S3. Nulos por columna, sin imputar ni borrar.** `handle_missing` aplica `MISSING_POLICY`: un nulo en `month`, `business_line` o `revenue_usd` hace fallar la carga (el target; imputarlo inventaría un mes y su estacionalidad, y el briefing §5 exige los 120 meses); en `active_contracts` y `avg_contract_value_usd`, que no son features, se informa del recuento y se sigue. En el dataset el recuento es 0.

**S4. Fuga: `active_contracts` y `avg_contract_value_usd` fuera de las features.** En el dataset, `revenue_usd ≈ active_contracts × avg_contract_value_usd` del mismo mes (error relativo máximo 0,30 %). Son el target factorizado y en una predicción a 24 meses no se conocen. Tampoco con retardo: solo servirían para el primer mes y sus retardos ya están en los del ingreso.

**S5. Target: crecimiento interanual en log, `z_t = log(y_t / y_{t-12})`.** Los árboles no predicen por encima del máximo de train (1.077.508,59 USD) y dos meses del test lo superan. `z` es estacionario (media 0,0425 en train y 0,0433 en el test) y la estacionalidad la aporta `y_{t-12}` al reconstruir: `ŷ_t = y_{t-12} · exp(ẑ_t)`.

**S6. Features causales y 72 filas.** Solo meses anteriores a `t` (retardos 1, 2, 3 y 12 de `z`; media y desviación de 3, 6 y 12 meses sobre `z.shift(1)`) o el calendario de `t`. Los 24 primeros meses se gastan en calcularlas: la matriz de entrenamiento tiene 72 filas (2018-01..2023-12). Coste aceptado por el usuario: a cambio, `z_lag_12` recoge la alternancia anual del crecimiento, y es con diferencia la feature más importante (permutación, en train).

**S7. `StandardScaler` dentro del `Pipeline`, sin efecto.** Lo exige el ticket. A un árbol no le cambia nada (una transformación afín creciente conserva el orden de cada feature): el script lo comprueba, con diferencia 0 en `z` y 0 USD en la predicción.

**S8. Random Forest y no XGBoost.** Con 72 filas, el bagging sobreajusta menos que el boosting; el RF se ajusta con 3 hiperparámetros y XGBoost necesita muchos más, imposibles de fijar con 4 particiones temporales; ninguno de los dos extrapola (lo resuelve el target), y XGBoost sería una dependencia no autorizada. Justificación completa al principio de `scripts/train_sales_forecast.py`.

**S9. Rejilla ampliada antes del test.** `GridSearchCV` con `TimeSeriesSplit(n_splits=4, test_size=12)` solo sobre las 72 filas. El primer óptimo (`max_depth=3`) estaba en el extremo de la rejilla; se amplió a `max_depth` [1, 2, 3, 5, None] × `min_samples_leaf` [2, 4, 8] × `max_features` [1.0, 0.5, `"sqrt"`] (45 combinaciones) antes de evaluar el test. Óptimo: `max_depth=2`, `max_features=1.0`, `min_samples_leaf=2`, con RMSE de `z` en CV de 0,0450 (la media del fold da 0,0566). Las diferencias entre profundidades (0,0450 a 0,0463) quedan dentro de la variación entre folds (desviación de 0,0039 a 0,0057).

**S10. Evaluación recursiva a 24 meses.** La predicción parte de 2023-12 y cada mes usa como features los meses anteriores, reales hasta 2023-12 o ya predichos: es la única evaluación que responde a la pregunta del briefing. La evaluación de un paso (features calculadas con los valores reales del test) no se usa ni se calcula: mediría un escenario que Finanzas no tiene (conocer el mes anterior real al planificar 24 meses), y por eso no está en `metrics.json`.

**S11. Banda oficial de los residuos del backtest.** Walk-forward solo sobre train: 25 orígenes mensuales (2020-12..2022-12), cada uno reentrenado y con predicción recursiva hasta 2023-12, 522 residuos `log(y/ŷ)`. Cuantiles P10–P90 por grupo de horizonte (1–6, 7–12, 13–18 y 19–24), ajustados para que la banda nunca se estreche al alargar el horizonte. La banda de los árboles (P10–P90 de la recursión con cada árbol) es solo de comparación: los árboles de un bosque están correlacionados y su dispersión no recoge todo el error.

**S12. Sesgo observado en train, sin corregir.** En el backtest, la mediana del residuo es casi 0 en los cuatro grupos (de −0,15 % a +0,11 %) y la media es +0,78 % en h 1–6. La banda de h 1–6 es asimétrica (−4,07 % / +6,13 %) por una cola por arriba, no por un desplazamiento de la mediana. Quedó fijado como decisión antes del test.

**S13. Reproducibilidad.** `random_state=42` en todo y `n_jobs=1` (con hilos, el bosque suma las predicciones de sus árboles en un orden variable y el último decimal deja de repetirse). Tres ejecuciones del entrenamiento dan `predictions.csv` idéntico byte a byte; el PNG, sin metadatos variables, también.

**S14. Métricas y referencias.** Funciones puras en `sales_forecasting.py`, probadas con casos calculados a mano. Las dos referencias solo leen train: «repetir 2023» y «2023 × crecimiento medio de train» (`× exp(k · z̄)`, con `z̄` la media de los 84 `z` de train y `k` = 1 en 2024 y 2 en 2025).

## 3. Resultados (test 2024-01..2025-12, media del real 959.363,25 USD)

| | RMSE % de la media | MAPE | MAE (USD) | Sesgo (USD / %) | K2 (R²) | Gini |
|---|---|---|---|---|---|---|
| **Modelo (RF recursivo)** | **4,08** | **3,45 %** | **32.645** | −10.981 / −1,14 % | **0,794** | **0,886** |
| Repetir 2023 | 7,31 | 6,01 % | 57.329 | −51.541 / −5,37 % | 0,341 | 0,676 |
| 2023 × crecimiento medio de train | 4,50 | 3,76 % | 35.368 | +8.381 / +0,87 % | 0,750 | 0,838 |

- **Frente a «2023 × crecimiento medio»** (`beats_baseline` en `metrics.json`): gana en MSE, RMSE, RMSE %, MAE, MAPE, R² y Gini; pierde en el sesgo absoluto (se queda corto 10.981 USD de media; la referencia se pasa 8.381). Frente a «repetir 2023» gana en las 8.
- **Por año:** el MAE es de 25.011 USD en 2024 y de 40.278 USD en 2025. El error crece con el horizonte, como en el backtest. El mayor error es agosto de 2025 (90.657 USD: el modelo predijo una caída más profunda que la real).
- **Cobertura:** banda oficial 21 de 24 (87,5 %; nominal 80 %). Con 24 meses es lo esperable: con una cobertura real del 80 %, 21 o más meses dentro salen en el 26 % de los casos. Fuera: 2024-10 (por debajo), 2025-08 y 2025-11 (por encima). Banda de los árboles: 15 de 24 (62,5 %), estrecha.
- **PSI:**
  - `revenue_usd`, train frente a test: 5,52. Lo dominan la tendencia y el ε = 1e-4 de los bins vacíos: 6 de 10 bins vacíos en el test, ≈ 0,69 cada uno (≈ 4,1 del total).
  - `z`, train frente a test: 0,356, 0 bins vacíos. Referencia «sin cambio real» (10.000 remuestreos con reemplazo de 24 de los 84 `z` de train, `random_state=42`): media 0,817, mediana 0,869, P95 1,742. El observado queda en el percentil 32: sin cambio. La aproximación asintótica, (bins − 1)/n + (bins − 1)/m ≈ 0,48, ignora los bins vacíos y por eso sale más baja. Los umbrales 0,1 y 0,25 no aplican con 24 puntos (el 99 % de las muestras sin cambio supera 0,1).
  - Por línea de negocio: no calculable (`null`), el CSV solo trae `consolidated`.
- **Memorización (RMSE de `z`):** 0,0337 dentro de muestra, 0,0450 en CV (train) y 0,0416 en el test recursivo (0,0321 en h 1–12, donde la base de `ẑ` y la del real coinciden). Train queda un 25 % por debajo de CV, una diferencia moderada; el test está al nivel de CV. Sin señal fuerte de memorización.

## 4. Suposiciones

- **K2 Score = R².** El ticket dice «K2 Score», que no es una métrica estándar; se toma el coeficiente de determinación, pendiente de confirmar con el tech lead.
- **«MSE en %» no se reporta:** el MSE está en USD²; el error relativo va como RMSE en % de la media del real.
- **PSI por línea de negocio:** no calculable con este CSV; no se inventan datos.
- **Gini:** normalizado, con los meses ordenados por predicción descendente y desempate estable por fecha.

## 5. Limitaciones

- **Ventaja no contrastada estadísticamente.** La mejora frente a «2023 × crecimiento medio» (0,4 puntos de RMSE %) sale de 24 meses; con tan pocos meses, una prueba como la de Diebold-Mariano tendría poca potencia. Decisión del usuario: no se calcula.
- **Un solo periodo de prueba:** un único origen (2023-12) y 24 meses. El backtest de train da una idea de la variabilidad, pero no sustituye a más años de prueba.
- **Dataset sintético y determinista** (briefing §5): la regularidad que hace funcionar al modelo es la de la serie generada; con datos reales habría que repetir la evaluación.
- **Solo el consolidado:** sin desglose por línea de negocio, no se sabe qué línea aporta el error.
- **El error crece con el horizonte** (MAE de 25.011 USD en 2024 y de 40.278 USD en 2025): para presupuestar a dos años, la banda importa más que la predicción puntual.
- **Residuos del backtest correlacionados:** los 25 orígenes comparten meses, así que los 522 residuos no son independientes y los cuantiles de la banda son menos precisos de lo que sugiere su número.
- **Rejilla elegida con 4 particiones temporales:** las profundidades de 1 a 5 son indistinguibles dentro de la variación entre folds.
- **`test_pipeline.py` no se ejecutó en el commit 5** (Windows App Control bloquea `_whenever` en el venv de `data/pipelines`); su última ejecución en verde fue con el árbol de `df36cae`, y desde entonces no cambió ni `conftest.py` ni `data/pipelines`.

## 6. Cómo reproducir

Desde la raíz, con el entorno de la raíz (`uv sync`; dependencias solo con uv):

```bash
uv run python -m pytest tests/pipelines/test_sales_forecast.py -W error  # 53 tests
uv run python scripts/train_sales_forecast.py     # unos minutos; predictions.csv y training_summary.json
uv run python scripts/evaluate_sales_forecast.py  # metrics.json, sin reentrenar
uv run python scripts/plot_sales_forecast.py      # forecast_test.png, sin reentrenar
```

Dos ejecuciones dan los mismos archivos byte a byte. `evaluate_sales_forecast.py` se niega a medir un `predictions.csv` distinto del congelado en `43647cf`.
