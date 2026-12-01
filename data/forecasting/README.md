# `data/forecasting` folder

Code for the **forecasting models** trained on data from `data/raw` (rule `.agents/rules/monorepo-structure.md`, `data/` row). Today it holds one: Nexova's monthly revenue forecast.

> _Versión en español: [README.es.md](./README.es.md)._

## Sales forecasting model: `sales_forecasting.py`

"Sales forecasting model" ticket. Brief: [`docs/sales-forecasting/briefing.md`](../../docs/sales-forecasting/briefing.md) (in Spanish). Laura (CEO) wants to know whether revenue for the coming months can be predicted before committing budget to an executive dashboard (§1). It is a feasibility study, not a deployed tool.

**Status (2026-12-01):** loading, validation, null handling, split and features, with their tests. **No model yet**, no script (`scripts/train_sales_forecast.py`) and no outputs (`data/eval/sales_forecasting/`).

| Piece | Where |
|---|---|
| Reusable logic (this module) | `data/forecasting/sales_forecasting.py` |
| Training script, thin layer (pending) | `scripts/train_sales_forecast.py` |
| Tests (8/2 split and no leakage) | `tests/pipelines/test_sales_forecast.py` |
| Dataset | `data/raw/nexova_sales.csv` (synthetic, deterministic, no personal data) |
| Outputs: chart, `metrics.json`, `predictions.csv` (pending) | `data/eval/sales_forecasting/` |

### Environment

The **root** uv project (`pyproject.toml` + `uv.lock`): pandas, numpy, scikit-learn, matplotlib and, for development only, pytest. It is neither the `data/pipelines` environment (Prefect) nor the `services/api` one. Dependencies only through uv, never pip.

```bash
uv sync                                                        # creates or updates .venv at the root
uv run python -m pytest tests/pipelines/test_sales_forecast.py # from the root
```

`python -m pytest`, because Windows Application Control may block `pytest.exe`. `uv run pytest tests/pipelines/` also works: that folder's `conftest.py` leaves `test_pipeline.py` out of collection without Prefect, and says so in the header.

### Why here and not in `data/process`

`data/process` is standard-library only (`AGENTS.md` §4 row), is copied into the `nexova-pipeline` image (`COPY process` and `PYTHONPATH` in `data/Dockerfile`) and is scanned by `services/job_runner/tests/test_architecture.py`, which forbids reading CSV files (`read_csv`). This folder is in no image and no other subproject's test scans it.

### What the module does

- **`load_sales(path)`:** reads the CSV and returns the 120 `consolidated` rows with a monthly index and the `revenue_usd`, `active_contracts` and `avg_contract_value_usd` columns, without changing any value. It fails (`SalesDataError`) if a column is missing, a business line is outside the brief's four, there are no `consolidated` rows, there is a null that is not allowed (see "Missing values"), a month is malformed, duplicated, missing or outside 2016-01..2025-12, or a revenue value is ≤ 0 (brief §5). `load_sales_with_report(path)` also returns the missing-value report.
- **`split_train_test(frame)`:** by date, no shuffling. Train 2016-01..2023-12 (96 months) and test 2024-01..2025-12 (24). It only accepts the complete, ordered series.
- **`yoy_log_ratio` target:** `z_t = log(y_t / y_{t-12})`. Trees cannot predict above the training maximum (1,077,508.59 USD) and two test months exceed it; `z` is stationary and stays within the training range. The forecast will be rebuilt as `ŷ_t = y_{t-12} · exp(ẑ_t)`.
- **`build_features(revenue)`:** only months before `t` or the calendar of `t`: `z_lag_{1,2,3,12}`, mean and standard deviation of `z_{t-w}..z_{t-1}` for w = 3, 6 and 12, `month_sin`/`month_cos`, `is_august` and `is_jan_feb`.
- **`training_data(frame)`:** `X_train` and `y_train` from training months only, complete rows only.
- **`fit_scaler(X)`:** a `StandardScaler` fitted on `X_train` only. It does not change a tree's result (an increasing affine transform keeps each feature's order); it is used because the ticket requires it.

### Missing values

`handle_missing` applies the `MISSING_POLICY` policy; `load_sales` calls it before filtering, and it returns the count per column. **No value is ever imputed and no row is ever dropped.** In the current dataset the count is 0 in every column.

| Column | If there is a null | Why |
|---|---|---|
| `month` | Loading fails | Without a month there is no series |
| `business_line` | Loading fails | Without a line there is no telling whether the row is `consolidated` |
| `revenue_usd` | Loading fails | It is the target: imputing it would invent a month and its seasonality, and the brief (§5) requires all 120 months |
| `active_contracts` | The count is reported and loading goes on | Not a feature (leakage, see below): only validated and documented |
| `avg_contract_value_usd` | The count is reported and loading goes on | Same |

`month` and `business_line` are counted over the whole CSV; the rest, over the `consolidated` rows.

### Decisions and their cost

- **Leakage:** in the dataset, `revenue_usd ≈ active_contracts × avg_contract_value_usd` for the same month (maximum relative error 0.30 %, median 0.14 %). Those two columns are the target, factorised, and in a 24-month forecast they are unknown. **They are not features, not even lagged:** lagged, they would only help the first month, and their lags are already in the revenue lags. They are loaded only to validate them.
- **24-month warm-up:** `z` needs 12 months, and `z_lag_12` and the 12-month window another 12. The training matrix has **72 rows (2018-01..2023-12)**, not 96. Accepted cost (user's decision, 2026-12-01): in exchange, `z_lag_12` captures the yearly alternation of growth (brief §4) without hand-coding it.
- **No tuning after seeing the test:** features, grid and band are fixed on train. Any later change is proposed first and documented as a later change.

### How the absence of leakage is tested

`tests/pipelines/test_sales_forecast.py` (29 tests): changing revenue from month `t` onwards changes no feature up to `t`; corrupting the test period (×1000, nulls or flipped sign) changes neither `X_train`, `y_train` nor the scaler, which sees 72 rows; no feature is a CSV column. The three leakage tests were checked against leaky mutants (unshifted window, `active_contracts` as a feature, features and scaler over the whole series): each one makes the suite fail.
