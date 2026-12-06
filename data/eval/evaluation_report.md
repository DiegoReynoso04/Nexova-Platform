# Evaluación técnica del modelo de predicción de ventas

Ticket «Evaluación técnica del modelo de predicción de ventas», rama `feature/regression-model-eval`. Modelo evaluado: el congelado en el commit `43647cf` (PR #41), sin cambios. Briefing: [`docs/sales-forecasting/briefing.md`](../../docs/sales-forecasting/briefing.md). Modelo y decisiones: [`docs/sales-forecasting/analysis.md`](../../docs/sales-forecasting/analysis.md).

> **Estado de este documento:** el método y los **criterios de diagnóstico (secciones 9 y 10) se escribieron antes de calcular la validación cruzada y las curvas** (commit `f7864e1`, igual que el modelo se congeló antes de evaluar el test) y no se han cambiado. Los resultados están en `sales_forecasting/fit_diagnosis.json` y `sales_forecasting/learning_curve.png`; dos casos que los criterios no previeron, la versión cruzada de la prueba de la acción y la lectura de la curva por tamaño se decidieron después de ver los números, en la sección 13, fechada. Las respuestas de arriba se apoyan en esa sección.

## Respuestas a las tres preguntas del ticket

1. **¿Underfitting, overfitting o bien ajustado? — Overfitting leve de varianza, concentrado en entrenamientos cortos:** con 48–60 meses el train está en el suelo de ruido (0,0309–0,0316 frente a F_low = 0,0305) y la validación dentro del 20 % del suelo (0,0461–0,0479 frente a 0,0517), en la frontera de bien ajustado; la regla literal da overfitting por un 1,3 % (E_val = 0,0524 frente a 0,0517) y depende del fold 1, que entrena con 12 meses (secciones 13.1 y 13.4).
2. **¿Qué tan estable es el desempeño si cambia la porción de datos de entrenamiento? — RMSE de validación de 0,0449 ± 0,0045 (CV 10 %) con los folds 2–5 y de 0,0509 ± 0,0140 (CV 28 %) con los 5:** las semillas 0–9 lo mueven ± 0,0002, así que la variación viene de los datos (el fold 1 y la fase de la alternancia anual, 0,0572 en años altos frente a 0,0415 en bajos), no del bosque (sección 8 y `fit_diagnosis.json`, `stability`).
3. **Si hay un problema, ¿cuál es la acción correctiva específica? — La acción del mapeo (quitar H) no mejora en ninguna versión (la cruzada gana en 1 de 5 folds, con una mejora media de −0,0008), así que no se cambia el modelo;** la recomendación concreta sale de la curva: la curva se aplana a partir de 24 meses (con 12 y 18 meses la validación empeora un 47 % y un 22 % frente a 36), y se recomienda un mínimo prudente de 36 meses de historia para entrenar o reentrenar (secciones 13.3 y 13.4).

---

## 1. Qué se evalúa y qué no

- **Modelo:** `StandardScaler` + `RandomForestRegressor(n_estimators=500, max_depth=2, min_samples_leaf=2, max_features=1.0, random_state=42, n_jobs=1)`, con las 14 features causales y el target `z_t = log(y_t / y_{t-12})` de `data/forecasting/sales_forecasting.py`. No se cambia nada del modelo.
- **Datos:** solo el set de entrenamiento: 96 meses (2016-01..2023-12), de los que salen 72 filas completas (2018-01..2023-12). **El test (2024-01..2025-12) no se usa para decidir nada.** Los resultados del test de la PR #41 se citan solo como contexto.
- **Qué se mide:** error de **un paso** (las features de cada mes con los valores reales de los meses anteriores). El test de la PR #41 fue **recursivo a 24 meses** (en 2025 la base es la predicción de 2024): las dos cifras no son comparables y el reporte no las compara.

## 2. Reproducibilidad (comprobada el 2026-12-06, antes de este commit)

Desde `main` actualizado (`499ccdb`, merge de la PR #41), con el entorno de la raíz:

- `uv lock --check`: el lock coincide con `pyproject.toml`.
- `uv run python -m pytest tests/pipelines/test_sales_forecast.py -W error`: 53 passed. (El primer intento falló al importar pandas porque el Control de aplicaciones de Windows bloqueó una DLL; los archivos no cambiaron y el segundo intento, con el mismo entorno, pasó.)
- `uv run python scripts/train_sales_forecast.py`: `predictions.csv` y `training_summary.json` salen **idénticos byte a byte** a los versionados (mismo hash de blob que `HEAD`), y el SHA-256 de `predictions.csv` con finales de línea LF es el congelado, `6611290568ad48801616fe548644456985e880fe85908b9e2c75d12e18b3bf8e`. `evaluate_sales_forecast.py` y `plot_sales_forecast.py` no se ejecutaron: leen el test.

El script de este ticket comprobará además, antes de calcular nada, que los hiperparámetros de `training_summary.json` son los de arriba y que los folds 2–5 de la sección 3 reproducen exactamente el RMSE de `z` por fold publicado en `training_summary.json` (`rmse_z_cv_train_folds`) y su referencia (`rmse_z_cv_train_mean_baseline`). Si algo no coincide, se detiene.

## 3. Validación cruzada temporal

`TimeSeriesSplit(n_splits=5, test_size=12, gap=0)` sobre las 72 filas, en orden y sin barajar. Los folds se identifican por **meses de calendario**, no por posición (ver sección 4).

| Fold | Filas de train | Meses de train | Validación |
|---|---|---|---|
| 1 | 12 | 2018-01..2018-12 | 2019-01..2019-12 |
| 2 | 24 | 2018-01..2019-12 | 2020-01..2020-12 |
| 3 | 36 | 2018-01..2020-12 | 2021-01..2021-12 |
| 4 | 48 | 2018-01..2021-12 | 2022-01..2022-12 |
| 5 | 60 | 2018-01..2022-12 | 2023-01..2023-12 |

Las features de las filas de 2018 leen ingresos desde 2016-01; eso no cambia el número de filas de train.

- **Bloques de un año completo:** cada bloque de validación tiene exactamente un agosto y un enero–febrero (briefing §4), así que los errores de los folds son comparables y su dispersión mide el efecto de los datos de entrenamiento, no la mezcla de meses de cada bloque.
- **Coste aceptado:** el fold 1 entrena con 12 filas, una por mes; no se parece a producción. Se reportan siempre las dos cifras, **folds 1–5** (lo que pide el ticket) y **folds 2–5** (los mismos bloques que la validación del grid de la PR #41).
- **`gap=0`:** las features son causales y el target es de un paso; un hueco haría falta con un target a varios pasos o con features que leyeran meses posteriores. Con 72 filas, un hueco de 12 costaría un fold entero.
- **Sesgo de selección:** los hiperparámetros se eligieron con los folds 2–5, así que su error de validación es algo optimista. La diferencia entre las combinaciones de la rejilla ya estaba dentro de la variación entre folds (`analysis.md`, S9). El fold 1 no se usó para elegir.

## 4. Fuga entre folds y escalado

**Por qué no hay fuga de validación a entrenamiento:** para una fila `t` de train del fold k, el target lee `y_t` e `y_{t-12}`, y las features leen `z_{t-1}..z_{t-12}`, es decir, `y_{t-24}..y_{t-1}`. Todo valor leído es de un mes `≤ t`, anterior al bloque de validación. Por eso calcular las features sobre los 96 meses de train antes de partir no deja pasar nada de la validación a las filas de entrenamiento. En sentido contrario sí: una fila de validación lee los valores reales de los meses anteriores, también los del propio bloque; es lo que define una predicción de un paso, y por eso el error de esta validación no es el de 24 meses.

**Cómo se prueba** (`tests/pipelines/`): se corrompen los ingresos desde el primer mes de validación del fold k (×1000, signo cambiado y nulos), se recalculan las filas supervisadas y se comprueba que en las filas de train de ese fold no cambian `X`, `y`, la media y la escala del scaler ni la predicción del modelo ajustado. Con nulos o signo cambiado, las filas de validación desaparecen (logaritmo sin definir), y por eso los folds se definen por mes y la comparación es por etiqueta de mes. Los tests se comprobarán contra mutantes con fuga (ventana sin desplazar y scaler ajustado con las 72 filas antes de partir).

**Escalado dentro de cada fold:** el `Pipeline` se clona y se ajusta en cada fold; el test comprueba que el scaler ha visto exactamente las filas de train del fold y que su media es la de esas filas. A un árbol el escalado no le cambia nada (`analysis.md`, S7), pero se ajusta donde debe.

## 5. Métricas

- **Espacio de diagnóstico: `z`.** Es la pérdida que optimizan el bosque (`squared_error`) y la rejilla (`neg_mean_squared_error`), y `z` es estacionaria, así que años distintos son comparables. Como `z` es un logaritmo de un cociente, un error de `z` de 0,01 equivale a un error relativo de un paso de ≈ 1 %.
- **Espacio de negocio: USD a un paso**, `ŷ_t = y_{t-12} · exp(ẑ_t)` con `y_{t-12}` real, en USD y en **% del ingreso medio del bloque** (el briefing §3 pide el error «como porcentaje del ingreso mensual promedio»; sin el %, los años finales parecerían peores solo por la tendencia).
- **Principal: RMSE.** Complementos: **MAE** y **sesgo con signo** (media de `ŷ − y`, > 0 si se pasa). Cifras de train (dentro de muestra, en las filas de train de cada fold) y de validación, por fold, en `z` y en USD. El cociente RMSE/MAE (≈ 1,25 si el error fuera normal) indica si el error se concentra en pocos meses.

**Por qué RMSE y no MAE.** El briefing **no dice nada** sobre el coste de sobreestimar frente a subestimar. Sí dice que Laura quiere saber si se pueden predecir los ingresos «antes de comprometer presupuesto en un dashboard ejecutivo completo» (§1), que el MSE se reporte «en USD² y también como porcentaje del ingreso mensual promedio» (§3) y que un Gini alto importa para distinguir un mes flojo de una caída anómala (§3). Razones para el RMSE:

1. El §3 pide el MSE; el RMSE es su raíz, en USD y con el mismo orden entre modelos.
2. Es la pérdida con la que se entrenó y se eligió el modelo: diagnosticar el ajuste con otra pérdida no sería coherente.
3. Castiga los fallos grandes. La frase de la caída anómala el briefing la liga al Gini (ordenar meses), no al MSE; al RMSE solo lo apoya de forma indirecta: con errores sin colas, una anomalía se ve.

Coste: con bloques de 12 meses, un agosto atípico mueve mucho el RMSE de su fold y aumenta la dispersión entre folds; por eso el MAE va al lado. **Suposición** (deducida del §1, no está en el briefing): al comprometer presupuesto, sobreestimar los ingresos cuesta más que quedarse corto; por eso se da el sesgo con su signo.

## 6. Referencias

1. **Media de `z`:** `DummyRegressor()` ajustado con las filas de train de cada fold, en los mismos folds.
2. **Persistencia:** `ẑ_t = z_{t-1}` (la feature `z_lag_1`), sin ajustar nada.
3. **Suelo de ruido, solo con los 96 meses de train.** Modelo: `log y_t = nivel del año + estacionalidad + e_t`. Entonces `z_t` contiene `e_t − e_{t-12}`; `e_{t-12}` ya pasó, así que un modelo ideal podría descontarlo. El error alcanzable a un paso queda entre:
   - **F_low = σ̂_e:** un modelo que conoce las desviaciones pasadas.
   - **F_high = √2 · σ̂_e:** un modelo que solo conoce la tendencia y la estacionalidad.

   Estimadores de `σ_e`:
   - **(i) Principal: regresión** de `log y` con un efecto por año, una pendiente dentro de cada año y un efecto por mes: 8 + 8 + 11 = 27 columnas, pero las 8 pendientes suman una función del mes, que ya recogen el año y el mes, así que hay 26 parámetros identificables y 70 grados de libertad: `σ̂_e = √(SSR / 70)`. *(Corregido el 2026-12-06 al implementarlo, antes de calcular nada: decía 27 parámetros y 69 grados de libertad. El margen de la sección 9 no cambia: 1/√(2 · 70) ≈ 8,45 %.)* Las caídas de agosto y las alzas de enero–febrero que varían de un año a otro quedan en `e`, porque no se pueden predecir.
   - **(ii) Control: diferencia a 24 meses.** Si el crecimiento alterna exactamente cada año (briefing §4), `z_t − z_{t-24} = e_t − e_{t-12} − e_{t-24} + e_{t-36}` y `σ̂_e² = Var(z_t − z_{t-24}) / 4`, con los 60 meses de 2019-01..2023-12.

   Si (ii) se aparta de (i) en más de un 17 % (dos errores estándar relativos de (i), ver sección 9), los criterios se evalúan con los dos y el reporte dice si la etiqueta cambia. Se dan también los residuos de (i) por grupo de meses (agosto, enero–febrero y resto).
   - **(iii) Control con el briefing, marcado como suposición:** si «±5 %» (§4) fuera una variación uniforme e independiente de cada mes y las caídas de agosto (15–25 %) y las alzas de enero–febrero (15–20 %) se sortearan cada año, la desviación de `log y` saldría de esos rangos. El briefing no dice qué distribución es, así que este valor no entra en los criterios.

## 7. Curva de aprendizaje

**`sklearn.model_selection.learning_curve` no sirve aquí.** En la versión instalada (scikit-learn 1.9.1, `model_selection/_validation.py`):

- línea 2075, `train_test_proportions.append((train[:n_train_samples], test))`: se queda con las **primeras** filas de cada fold, las más antiguas, y separa el train de la validación;
- línea 2036, `n_max_training_samples = len(cv_iter[0][0])`: el tamaño máximo es el del train del **primer** fold, que con `TimeSeriesSplit` es el menor (12 filas aquí);
- `shuffle=True` rompería el orden.

**Curva propia:** para cada tamaño `n` y cada fold, se entrena con los **`n` meses inmediatamente anteriores al bloque de validación** (el último mes de train es siempre el anterior al primer mes de validación) y se mide el RMSE de `z` dentro de muestra en esas `n` filas y en el bloque de validación. Media ± desviación (ddof = 1) entre folds.

| `n` | Bloques de validación |
|---|---|
| 12, 18, 24, 30, 36 | **2021, 2022 y 2023** (panel principal: los mismos tres bloques para todos los tamaños) |
| 48 | 2022 y 2023 (extensión) |
| 60 | 2023 (extensión, sin desviación) |

Con bloques distintos para cada `n`, el tamaño se confundiría con el año; por eso el panel principal fija los bloques, y los tamaños de la extensión van con otro marcador y su número de folds. No se baja de 12: con menos de un año falta algún mes en train. Con 3 folds la desviación es poco precisa, y el reporte lo dice. Imagen: `data/eval/sales_forecasting/learning_curve.png`.

## 8. Estabilidad (pregunta 2)

- **Entre folds:** media ± desviación (ddof = 1) del RMSE de validación por fold, coeficiente de variación, rango, y en cuántos folds gana a la media y a la persistencia. Folds 1–5 y 2–5.
- **En la curva:** a `n` fijo, la desviación entre bloques (qué datos entran); entre tamaños, el cambio de la media (cuántos datos entran).
- **Fold peor:** su error cuadrático por mes y por grupo (agosto, enero–febrero y resto); el `z` de su agosto frente a los agostos de train; y la fase de la alternancia del crecimiento (año alto o bajo según la media de `z` del año, de los datos).
- **Estabilidad de la etiqueta:** la regla de la sección 9 aplicada a cada fold.
- **Semillas:** la validación cruzada completa con `random_state` 0..9 (solo diagnóstico; el modelo sigue siendo el de `random_state=42`), para separar el azar del bosque del de los datos.

## 9. Criterios de diagnóstico (escritos antes de calcular)

Todas las cantidades son RMSE de `z` a un paso con los folds de la sección 3:

- **E_val:** raíz del MSE medio de los 5 folds de validación (igual que en la PR #41); se dan también la media ± desviación por fold.
- **E_tr:** RMSE dentro de muestra en las filas de train de cada fold, promediado entre folds.
- **G = E_val / E_tr** (brecha).
- **D:** E_val del `DummyRegressor` en los mismos folds; **S = 1 − E_val / D** (mejora sobre la media).
- **F_low y F_high:** el suelo de la sección 6.

Reglas, en este orden; la primera que se cumple da la etiqueta:

1. **Underfitting** si S < 0,10, o si E_val > 1,2 · F_high y G < 1,2. Se confirma con la curva: la validación se aplana (el cambio de su media entre `n` = 30 y `n` = 36 es menor que la desviación entre folds en `n` = 36) por encima de 1,2 · F_high.
2. **Overfitting** si E_val > 1,2 · F_high y, además, G ≥ 1,5 o E_tr < 0,8 · F_low. Se confirma con la curva: la validación sigue bajando entre `n` = 30 y `n` = 36 (más que la desviación entre folds en `n` = 36) y la brecha se cierra.
3. **Bien ajustado** si E_val ≤ 1,2 · F_high, S ≥ 0,10 y G < 1,5. Si además E_tr < F_low, se anota «memoriza algo de ruido sin coste fuera de muestra».
4. **Zona intermedia** (lo que no encaja arriba): decide la curva; si la validación baja con `n` (regla de la 2) es **overfitting**, y si se aplana (regla de la 1), **underfitting**. Si no hace ninguna de las dos cosas, se dice así, con los números, y se toma la etiqueta de la regla con el umbral más cercano.

Una diferencia menor que la desviación entre folds dividida por √k (k = número de folds) se trata como cero.

**Por qué esos umbrales:**

- **G = 1,5.** El error dentro de muestra es optimista incluso con un ajuste correcto: para un modelo con `p` grados de libertad efectivos y `n` filas, E_val / E_tr ≈ √((n + p) / (n − p)) (Hastie, Tibshirani y Friedman, *The Elements of Statistical Learning*, §7.4). Con `n` = 36–60 y `p` ≈ 5–10, eso da 1,09–1,33: una brecha por debajo de 1,5 no indica más sobreajuste del esperable. 1,2 separa una brecha pequeña de una moderada.
- **1,2 · F.** `σ̂_e` con 70 grados de libertad (69 hasta la corrección de la sección 6) tiene un error relativo de ≈ 1/√(2 · 70) ≈ 8,5 %; dos errores estándar son ≈ 17 %. Un error dentro del 20 % del suelo no se distingue del suelo con estos datos.
- **0,8 · F_low.** Un error de train un 20 % por debajo del ruido que ni un modelo ideal puede predecir solo se explica memorizando ese ruido.
- **S = 0,10.** Ganar a la media de `z` por menos de un 10 % es no haber aprendido la estructura de la serie.

**Lo que ya se conocía antes de escribir estos criterios** (publicado en `data/eval/sales_forecasting/training_summary.json`, PR #41): RMSE de `z` dentro de muestra con las 72 filas, 0,0337; en la validación de 4 folds del grid, 0,0450; la media de `z` en esos folds, 0,0566. De ahí salen una brecha de ≈ 1,34 y una mejora de ≈ 0,20, pero con un E_tr distinto del de estos criterios (aquí es por fold, no con las 72 filas). Los umbrales salen de los argumentos de arriba, no de esos números. Son nuevos el suelo de ruido, el fold 1, el error de train por fold, las referencias de persistencia y las curvas.

## 10. Medidas para la acción correctiva y mapeo (escritos antes de calcular)

Salga la etiqueta que salga, se miden siempre, sobre los residuos de validación de cada fold (`r_t = z_t − ẑ_t`):

- **(a) Estructura bienal no aprovechada:** correlación de Pearson entre `r_t` y `z_{t-24}`, conjunta con los 60 meses de validación y por fold. Hay **señal** si |r| conjunta ≥ 2/√60 (≈ 0,26) **y** tiene el mismo signo en al menos 4 de los 5 folds. (Todos los meses de validación, desde 2019-01, tienen `z_{t-24}`.)
- **(b) Importancia por permutación en validación, por fold:** aumento del MSE de `z` del bloque de validación al permutar cada feature (`permutation_importance`, 30 repeticiones, `random_state=42`). Una feature es **dañina** si su importancia media es **negativa** (permutarla mejora la validación) en al menos 4 de los 5 folds. Una importancia ≈ 0 (la feature no se usa) no es un problema y no cuenta. Sea **H** el conjunto de features dañinas.

La acción sale del patrón medido; se prueba **una** variante declarada aquí:

| Etiqueta | (a) | (b) | Acción que se prueba |
|---|---|---|---|
| Overfitting | cualquiera | H no vacío | Quitar las features de H |
| Overfitting | cualquiera | H vacío | `min_samples_leaf` de 2 a 4 |
| Underfitting | señal | cualquiera | Añadir `z_lag_24` |
| Underfitting | sin señal | cualquiera | `max_depth` de 2 a 3 (sesgo indicado por la curva aplanada) |
| Bien ajustado | señal | cualquiera | Añadir `z_lag_24` (si además H no está vacío, se informa de H sin probarlo) |
| Bien ajustado | sin señal | H no vacío | Quitar las features de H |
| Bien ajustado | sin señal | H vacío | **Ninguna:** el reporte dice «no hay problema de ajuste», con sus números. No se propone «más historia» ni nada que no salga de una medida |

En la zona intermedia vale la fila de la etiqueta que asigne la regla 4. `z_lag_24` cuesta 12 meses de calentamiento más (60 filas, 2019-01..2023-12): esa variante se valida con `TimeSeriesSplit(n_splits=4, test_size=12)` sobre sus 60 filas, con bloques de validación 2020–2023, y se compara con el modelo congelado en esos mismos cuatro bloques (folds 2–5 de la sección 3, con su train desde 2018-01).

## 11. Cómo se comprueba la acción (solo con train)

- Validación cruzada de la sección 3 (o la de 4 folds para `z_lag_24`), con la variante y con el modelo congelado en los mismos folds; diferencias por parejas, fold a fold.
- **Se acepta** si baja el RMSE de validación en al menos 4 de 5 folds (3 de 4 con `z_lag_24`), la mejora media supera su error estándar (desviación de las diferencias / √k) **y** la firma del diagnóstico se mueve como se espera: la brecha G baja si era overfitting; E_val se acerca al suelo si era underfitting; |r| con `z_{t-24}` baja si se añadió `z_lag_24`.
- Si no se acepta, el reporte lo dice («la acción medida no mejora el ajuste») y no se propone otra.
- Limitación: 4 de 5 folds es una prueba débil (p ≈ 0,19 unilateral con una prueba del signo); el reporte lo dirá.
- **La acción no se aplica al modelo de producción en este ticket:** queda como propuesta para un ticket con su propia congelación. El test no se toca.

## 12. Archivos de este ticket

| Qué | Dónde |
|---|---|
| Lógica pura (folds, validación cruzada de un paso, curva, suelo de ruido, referencias, medidas (a) y (b)); recibe una función que crea el modelo sin ajustar | `data/forecasting/sales_forecast_evaluation.py` |
| Script (capa fina; importa `make_pipeline` de `scripts/train_sales_forecast.py`) | `scripts/diagnose_sales_forecast.py` |
| Resultados y curva | `data/eval/sales_forecasting/fit_diagnosis.json` y `learning_curve.png` |
| Tests (orden cronológico de los folds, fuga, escalado, ventanas de la curva, suelo con una serie sintética) | `tests/pipelines/test_sales_forecast_evaluation.py` |

## 13. Aclaraciones posteriores a los resultados (2026-12-06)

> Decididas por el autor del ticket **después de ver los números**, no antes. Las secciones 9 y 10 no se cambian: esta sección dice cómo se resuelven dos casos que no previeron. Las cifras salen de `sales_forecasting/fit_diagnosis.json` (claves `final_label`, `diagnosis` y `diagnosis_by_fold`); aquí van redondeadas.

### 13.1 Etiqueta global: «overfitting leve (de varianza)»

**Qué dieron las reglas, al pie de la letra.** Con los 5 folds se cumple la regla 2: E_val = 0,0524 > 1,2 · F_high = 0,0517 y G = 2,10 ≥ 1,5. Pero la confirmación con la curva que pide esa misma regla **no se cumple**: entre `n` = 30 y `n` = 36 la validación baja 0,0015 (de 0,0491 a 0,0476), menos que la desviación entre folds en `n` = 36 (0,0067), y la brecha no se cierra (train pasa de 0,0281 a 0,0283). Una curva plana es la confirmación de la regla 1, y la regla 4 diría «underfitting».

**Decisión.** La etiqueta global es **overfitting leve (de varianza)**. **No se aplica la regla 4**: su «curva plana → underfitting» contradice la definición del ticket (underfitting es fallar incluso en train), y aquí el error de train está *por debajo* del suelo de ruido: E_tr = 0,0250 con los 5 folds y 0,0280 con los folds 2–5, ambos menores que F_low = 0,0305.

**Evidencia:**

- **Memoriza ruido:** E_tr < F_low (0,0250 y 0,0280 frente a 0,0305). Ningún modelo debería bajar del ruido que no se puede predecir sin haber aprendido parte de él. *(Lectura incompleta, sin matizar el tamaño de entrenamiento: ver 13.4.)*
- **Brecha por encima de la esperable:** G = 2,10 (5 folds) y 1,61 (folds 2–5), por encima del 1,09–1,33 que da un ajuste correcto con estos tamaños (sección 9).
- **Features que restan:** las cuatro de H (`z_lag_1`, `z_roll_mean_3`, `z_roll_std_12`, `month_cos`) tienen importancia por permutación negativa en validación en al menos 4 de los 5 folds (medida (b) de la sección 10).
- **La curva plana con brecha persistente** dice que más datos no lo corrigen *en este rango* de tamaños; no indica sesgo, porque el train no falla.

**Por qué «leve» y por qué está en la frontera:**

- La regla 2 se cumple por un **1,3 %** (0,0524 frente al límite 0,0517).
- Ese margen **depende del fold 1**, el que entrena con 12 filas: con los folds 2–5, E_val = 0,0450 queda **por debajo** del límite, y la regla 2 no se cumpliría.
- La confirmación con la curva que la regla 2 pedía **no se cumplió** (`rule_2_curve_confirmation_met: false`).

La etiqueta queda, por tanto, **en la frontera entre «bien ajustado» y «overfitting leve»**: la brecha y el error de train bajo el suelo inclinan hacia el overfitting, y el margen sobre el límite es pequeño y depende de un solo fold.

### 13.2 Etiquetas por fold: no se fuerzan

Por fold se dan los números y la regla que se cumple, sin etiqueta (en el JSON, `label: null`): con un solo bloque de 12 meses, la confirmación con la curva no se puede aplicar fold a fold.

| Fold | Validación | E_val | E_tr | D | G | S | Regla que se cumple | E_tr < F_low |
|---|---|---|---|---|---|---|---|---|
| 1 | 2019 | 0,0750 | 0,0128 | 0,0724 | 5,85 | −0,036 | 1 (S < 0,10) | sí |
| 2 | 2020 | 0,0440 | 0,0236 | 0,0526 | 1,87 | 0,163 | 4 (ninguna de las tres) | sí |
| 3 | 2021 | 0,0487 | 0,0262 | 0,0627 | 1,86 | 0,224 | 4 (ninguna de las tres) | sí |
| 4 | 2022 | 0,0389 | 0,0307 | 0,0531 | 1,27 | 0,268 | 3 | no |
| 5 | 2023 | 0,0479 | 0,0316 | 0,0573 | 1,51 | 0,164 | 4 (ninguna de las tres) | no |

**Fold 1:** S < 0,10 (regla 1) convive con E_tr = 0,0128, muy por debajo de F_low = 0,0305: con 12 filas, el modelo memoriza y no generaliza. No es underfitting en el sentido del ticket.

### 13.3 Prueba de la acción: versión de la sección 11 y versión cruzada

La fila del mapeo (sección 10) para overfitting con H no vacío es **quitar H** (`z_lag_1`, `z_roll_mean_3`, `z_roll_std_12`, `month_cos`). La versión de la sección 11 es **circular**: H se eligió con la importancia medida en los mismos cinco bloques de validación con los que se puntúa la variante. Por eso se añade, **después de ver los resultados**, una versión cruzada que es la que decide:

- **Versión cruzada:** para cada fold k, H_k son las features con importancia por permutación negativa en al menos 3 de los **otros** 4 folds. Se quita H_k, se reentrena con el train del fold k y se mide en su validación.
- **Aceptación:** la regla de la sección 11 aplicada a la versión cruzada: gana en al menos 4 de 5 folds, la mejora media por parejas supera su error estándar y G baja.
- **Si la versión cruzada no se acepta,** el reporte dice «la acción medida no mejora el ajuste» y no se propone otra.

Resultados (RMSE de `z` a un paso; base = modelo congelado; mejora = base − variante, positiva si la variante acierta más):

| Fold | Validación | Base | Sección 11 | Mejora | Cruzada | Mejora |
|---|---|---|---|---|---|---|
| 1 | 2019 | 0,0750 | 0,0765 | −0,0015 | 0,0772 | −0,0022 |
| 2 | 2020 | 0,0440 | 0,0422 | +0,0018 | 0,0433 | +0,0007 |
| 3 | 2021 | 0,0487 | 0,0492 | −0,0005 | 0,0506 | −0,0019 |
| 4 | 2022 | 0,0389 | 0,0388 | +0,0001 | 0,0390 | −0,0001 |
| 5 | 2023 | 0,0479 | 0,0482 | −0,0003 | 0,0483 | −0,0004 |

| | Base | Sección 11 | Cruzada |
|---|---|---|---|
| E_val | 0,0524 | 0,0527 | 0,0534 |
| E_tr | 0,0250 | 0,0252 | 0,0254 |
| G | 2,098 | 2,093 | 2,106 |
| Folds en que gana | — | 2 de 5 | 1 de 5 |
| Mejora media (error estándar) | — | −0,00009 (0,00055) | −0,00079 (0,00056) |
| ¿Se acepta? | — | no | **no** |

**Veredicto: la acción medida no mejora el ajuste.** No se acepta en ninguna de las dos versiones: ni siquiera la circular, que tiene ventaja, gana en más de 2 folds, y la cruzada empeora el error medio y no reduce la brecha (G sube de 2,098 a 2,106). Siguiendo la aclaración, no se propone otra acción. La acción no se aplicó al modelo de producción y el test no se ha leído.

Notas:

- H_k tiene **6 features en cada fold**, frente a las 4 de H: «al menos 3 de 4» es un umbral más laxo que «al menos 4 de 5». Las 4 de H están en todos los H_k; el resto varía por fold (`fit_diagnosis.json`, `action_test.cross.removed`).
- 4 de 5 folds es una prueba débil (p ≈ 0,19 unilateral con una prueba del signo).
- H_k de un fold temprano sale de la importancia medida en los bloques de folds posteriores, cuyos modelos entrenaron con el bloque de validación de k: ese bloque no puntúa la selección, pero tampoco es «solo pasado».

### 13.4 Precisión posterior: la curva por tamaño de entrenamiento (2026-12-06)

Las medias E_tr y G de 13.1 mezclan folds que entrenan con 12, 24, 36, 48 y 60 filas. La curva de aprendizaje (`learning_curve` en `fit_diagnosis.json`, sin recalcular nada) las separa por tamaño `n`:

| `n` (meses) | Bloques de validación | Validación (media ± desv.) | Train (media ± desv.) | G = val / train | Validación frente a `n` = 36 | Train frente a F_low = 0,0305 | Validación frente a 1,2 · F_high = 0,0517 |
|---|---|---|---|---|---|---|---|
| 12 | 2021–2023 | 0,0701 ± 0,0091 | 0,0210 ± 0,0021 | 3,34 | +47,4 % | por debajo | por encima |
| 18 | 2021–2023 | 0,0580 ± 0,0063 | 0,0243 ± 0,0034 | 2,39 | +22,0 % | por debajo | por encima |
| 24 | 2021–2023 | 0,0494 ± 0,0051 | 0,0260 ± 0,0017 | 1,90 | +3,7 % | por debajo | dentro |
| 30 | 2021–2023 | 0,0491 ± 0,0083 | 0,0281 ± 0,0034 | 1,75 | +3,2 % | por debajo | dentro |
| 36 | 2021–2023 | 0,0476 ± 0,0067 | 0,0283 ± 0,0024 | 1,68 | — | por debajo | dentro |
| 48 | 2022–2023 (2 folds) | 0,0461 ± 0,0103 | 0,0309 ± 0,0003 | 1,49 | −3,1 % | en el suelo | dentro |
| 60 | 2023 (1 fold) | 0,0479 | 0,0316 | 1,51 | +0,6 % | en el suelo | dentro |

Las filas de 48 y 60 usan menos bloques que las de 12–36 y no son del todo comparables con ellas. En los mismos bloques, al pasar de 36 a 48 y 60 meses: en 2023 (fold 5), la validación va de 0,0536 a 0,0534 y 0,0479 y el train, de 0,0278 a 0,0310 y 0,0316; en 2022 (fold 4), la validación va de 0,0405 a 0,0389 y el train, de 0,0310 a 0,0307.

**Precisión a la etiqueta (decisión 1, que se mantiene):** el exceso de varianza se concentra en los entrenamientos cortos. En media, E_tr queda por debajo de F_low solo con 36 filas o menos; con 48–60 está en el suelo. La brecha se cierra al crecer `n` (G de 3,34 con 12 meses a 1,49–1,51 con 48–60), aunque no baja al 1,09–1,33 esperable sin sobreajuste. Al tamaño de producción (72 meses, más que cualquier fold), el modelo está **en la frontera de bien ajustado**. Que quitar H no mejore (13.3) es coherente con esto: el sobreajuste que queda no viene de unas features concretas, sino de entrenar con poca historia.

**Lectura anterior, incompleta.** En 13.1 se leyó «E_tr < F_low ⇒ memoriza ruido» sin matizar el tamaño: es cierto para los folds de 36 filas o menos, que pesan en la media de los 5 folds, pero no con 48–60.

**Recomendación que sale de la curva:** la curva se aplana a partir de 24 meses; se recomienda un mínimo prudente de 36 meses de historia para entrenar o reentrenar. Con 12 y 18 meses la validación empeora un 47 % y un 22 % frente a 36; entre 24 y 36 la diferencia (3–4 %) es menor que la desviación entre folds, y 36 deja margen sobre el punto en que se aplana.

### 13.5 Observación para un ticket futuro: el sesgo alterna con la fase (sin probar)

El sesgo con signo de la validación cambia de signo con la fase de la alternancia anual en 5 de 5 folds: el modelo se queda corto en los años altos y se pasa en los bajos.

| Fold | Validación | Fase | Sesgo de `z` | Sesgo en USD (% del ingreso medio) |
|---|---|---|---|---|
| 1 | 2019 | alta | −0,0598 | −5,89 % |
| 2 | 2020 | baja | +0,0063 | +0,60 % |
| 3 | 2021 | alta | −0,0185 | −1,65 % |
| 4 | 2022 | baja | +0,0119 | +1,24 % |
| 5 | 2023 | alta | −0,0100 | −1,22 % |

Queda como **hipótesis** para un ticket futuro, con sus criterios escritos antes de calcular. No es una acción de este ticket y no se ha probado nada.

### 13.6 RMSE frente a MAE por fold

La justificación de la sección 5 no cambia. Como evidencia de si el error se concentra en pocos meses, el cociente RMSE/MAE de validación por fold (≈ 1,25 si el error fuera normal; orientativo con 12 meses):

| Fold | Validación | RMSE/MAE de `z` | RMSE/MAE en USD |
|---|---|---|---|
| 1 | 2019 | 1,21 | 1,21 |
| 2 | 2020 | 1,21 | 1,21 |
| 3 | 2021 | 1,45 | 1,39 |
| 4 | 2022 | 1,17 | 1,17 |
| 5 | 2023 | 1,16 | 1,11 |

Solo el fold 3 (2021) concentra el error en pocos meses. En los otros cuatro el error se reparte, incluido el fold 1: su error es grande, pero repartido entre muchos meses (sesgo de −0,060, sección 13.5), no unos pocos meses atípicos.
