# Carpeta `data/forecasting`

Código de los **modelos de predicción** entrenados con datos de `data/raw` (regla `.agents/rules/monorepo-structure.md`, fila `data/`). Hoy contiene uno: la predicción de ingresos mensuales de Nexova.

> _English version: [README.md](./README.md)._

## Modelo de predicción de ventas: `sales_forecasting.py`

Ticket «Modelo de predicción de ventas». Briefing: [`docs/sales-forecasting/briefing.md`](../../docs/sales-forecasting/briefing.md). Laura (CEO) quiere saber si se pueden predecir los ingresos de los próximos meses antes de comprometer presupuesto en un dashboard ejecutivo (§1). Es un estudio de viabilidad, no una herramienta desplegada.

**Estado (2026-12-01):** carga, validación, tratamiento de nulos, split y features, con sus tests. **Todavía sin modelo**, sin script (`scripts/train_sales_forecast.py`) y sin salidas (`data/eval/sales_forecasting/`).

| Pieza | Dónde |
|---|---|
| Lógica reutilizable (este módulo) | `data/forecasting/sales_forecasting.py` |
| Script de entrenamiento, capa fina (pendiente) | `scripts/train_sales_forecast.py` |
| Tests (split 8/2 y ausencia de fuga) | `tests/pipelines/test_sales_forecast.py` |
| Dataset | `data/raw/nexova_sales.csv` (sintético, determinista, sin datos personales) |
| Salidas: gráfico, `metrics.json`, `predictions.csv` (pendiente) | `data/eval/sales_forecasting/` |

### Entorno

El proyecto de uv de la **raíz** (`pyproject.toml` + `uv.lock`): pandas, numpy, scikit-learn, matplotlib y, solo en desarrollo, pytest. No es el entorno de `data/pipelines` (Prefect) ni el de `services/api`. Dependencias solo con uv, nunca con pip.

```bash
uv sync                                                        # crea o actualiza .venv en la raíz
uv run python -m pytest tests/pipelines/test_sales_forecast.py # desde la raíz
```

`python -m pytest`, porque el Control de aplicaciones de Windows puede bloquear `pytest.exe`. `uv run pytest tests/pipelines/` también funciona: el `conftest.py` de esa carpeta no recoge `test_pipeline.py` sin Prefect, y lo dice en la cabecera.

### Por qué aquí y no en `data/process`

`data/process` es solo librería estándar (fila de `AGENTS.md` §4), entra en la imagen `nexova-pipeline` (`COPY process` y `PYTHONPATH` en `data/Dockerfile`) y lo recorre `services/job_runner/tests/test_architecture.py`, que prohíbe leer CSV (`read_csv`). Esta carpeta no entra en ninguna imagen ni la recorre ningún test de otro subproyecto.

### Qué hace el módulo

- **`load_sales(path)`:** lee el CSV y devuelve las 120 filas `consolidated` con índice mensual y las columnas `revenue_usd`, `active_contracts` y `avg_contract_value_usd`, sin cambiar ningún valor. Falla (`SalesDataError`) si falta una columna, hay una línea de negocio fuera de las cuatro del briefing, no hay filas `consolidated`, hay un nulo de los que no se admiten (ver «Tratamiento de nulos»), un mes mal formado, repetido, ausente o fuera de 2016-01..2025-12, o un ingreso ≤ 0 (briefing §5). `load_sales_with_report(path)` devuelve además el informe de nulos.
- **`split_train_test(frame)`:** por fecha, sin barajar. Train 2016-01..2023-12 (96 meses) y test 2024-01..2025-12 (24). Solo admite la serie completa y ordenada.
- **Target `yoy_log_ratio`:** `z_t = log(y_t / y_{t-12})`. Los árboles no predicen por encima del máximo de train (1.077.508,59 USD) y dos meses del test lo superan; `z` es estacionario y queda dentro del rango de train. La predicción se reconstruirá con `ŷ_t = y_{t-12} · exp(ẑ_t)`.
- **`build_features(revenue)`:** solo meses anteriores a `t` o calendario de `t`: `z_lag_{1,2,3,12}`, media y desviación de `z_{t-w}..z_{t-1}` con w = 3, 6 y 12, `month_sin`/`month_cos`, `is_august` e `is_jan_feb`.
- **`training_data(frame)`:** `X_train` e `y_train` solo con meses de train y solo filas completas.
- **`fit_scaler(X)`:** `StandardScaler` ajustado solo con `X_train`. A un árbol no le cambia el resultado (una transformación afín creciente conserva el orden de cada feature); se usa porque lo exige el ticket.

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
- **Sin ajustar después de ver el test:** features, rejilla y banda se fijan con train. Cualquier cambio posterior se propone antes y queda documentado como posterior.

### Cómo se prueba la ausencia de fuga

`tests/pipelines/test_sales_forecast.py` (29 tests): cambiar los ingresos desde un mes `t` en adelante no cambia ninguna feature hasta `t`; corromper el test (×1000, nulos o signo cambiado) no cambia `X_train`, `y_train` ni el escalado, que ve 72 filas; ninguna feature es una columna del CSV. Los tres tests de fuga se comprobaron contra mutantes con fuga (ventana sin desplazar, `active_contracts` como feature, features y escalado con toda la serie): los tres hacen fallar la suite.
