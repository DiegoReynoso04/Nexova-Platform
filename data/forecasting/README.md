# `data/forecasting` folder

Code for the **forecasting models** trained on data from `data/raw` (rule `.agents/rules/monorepo-structure.md`, `data/` row). Today it holds one: Nexova's monthly revenue forecast.

> _Versión en español: [README.es.md](./README.es.md)._

## Sales forecasting model: `sales_forecasting.py`

"Sales forecasting model" ticket. Brief: [`docs/sales-forecasting/briefing.md`](../../docs/sales-forecasting/briefing.md) (in Spanish). Laura (CEO) wants to know whether revenue for the coming months can be predicted before committing budget to an executive dashboard (§1). It is a feasibility study, not a deployed tool.

**Status (2026-12-02):** loading, validation, missing-value handling, split, features, recursive forecast, backtest, band, baselines and metrics, with their tests; training and evaluation scripts, `predictions.csv`, `training_summary.json` and `metrics.json`. **The grid, the features and the band were fixed in commit 43647cf, before the test was evaluated.** Chart in `data/eval/sales_forecasting/forecast_test.png` and analysis in [`docs/sales-forecasting/analysis.md`](../../docs/sales-forecasting/analysis.md) (in Spanish).

| Piece | Where |
|---|---|
| Reusable logic (this module) | `data/forecasting/sales_forecasting.py` |
| Scripts, thin layers: training, evaluation and chart (the last two without refitting) | `scripts/train_sales_forecast.py`, `scripts/evaluate_sales_forecast.py` and `scripts/plot_sales_forecast.py` |
| Tests (8/2 split and no leakage) | `tests/pipelines/test_sales_forecast.py` |
| Dataset | `data/raw/nexova_sales.csv` (synthetic, deterministic, no personal data) |
| Outputs: `predictions.csv`, `training_summary.json` (training diagnostics), `metrics.json` and `forecast_test.png` | `data/eval/sales_forecasting/` |

### Results on the test period (2024-01..2025-12)

**For Finance:** yes, it is feasible. Forecasting 24 months in a row without seeing any actual data from those months, the model is off by about **USD 32,600 a month on average (3.45 %)**, and its confidence band contains the actual revenue in **21 of the 24 months**. The advantage over a simple rule ("each month of 2023 × the 2016–2023 mean growth") is small (3.45 % against 3.76 % mean error) and has not been tested statistically. What makes the forecast possible is the regularity of the series: a stable seasonality and a year-over-year growth that alternates, which the simple rule also exploits.

![Recursive 2024–2025 forecast with its P10–P90 band against the actual values](../eval/sales_forecasting/forecast_test.png)

[`forecast_test.png`](../eval/sales_forecasting/forecast_test.png): 2022–2023 of train as context, the test actuals, the forecast and the official band. The tree band is not drawn (see below). The figures come from [`metrics.json`](../eval/sales_forecasting/metrics.json) (model from commit 43647cf, unrounded); full analysis in [`docs/sales-forecasting/analysis.md`](../../docs/sales-forecasting/analysis.md) (in Spanish).

| | RMSE % of the mean | MAPE | MAE (USD) | Bias (USD / %) | K2 (R²) | Gini |
|---|---|---|---|---|---|---|
| **Model (RF, recursive over 24 months)** | **4.08** | **3.45 %** | **32,645** | −10,981 / −1.14 % | **0.794** | **0.886** |
| Baseline "repeat 2023" | 7.31 | 6.01 % | 57,329 | −51,541 / −5.37 % | 0.341 | 0.676 |
| Baseline "2023 × mean training growth" | 4.50 | 3.76 % | 35,368 | +8,381 / +0.87 % | 0.750 | 0.838 |

Against "2023 × mean growth", the model wins on 7 of 8 metrics and loses on absolute bias. **The advantage has not been tested statistically; with 24 months the test would have little power.**

#### What each metric measures

- **MSE (1,534 million USD²):** mean of the squared errors. It punishes the worst months hard, but it is in USD² and does not read as money.
- **RMSE as % of the mean (4.08 %):** the square root of the MSE (USD 39,165) divided by the test mean revenue (USD 959,363). A "typical" error that weighs the months with large misses more. An "MSE in %" makes no sense: the MSE is in USD².
- **MAE (USD 32,645):** how far off each month is on average, whatever the sign.
- **MAPE (3.45 %):** the same, as a % of each month's revenue.
- **Bias (USD −10,981, −1.14 %):** whether it overshoots or falls short on average. The model falls slightly short, the prudent side for budgeting.
- **K2 Score (0.794):** **assumption**: taken as R², the share of the month-to-month variation in revenue that the forecast explains. The ticket says "K2 Score", which is not a standard metric; to be confirmed with the tech lead.
- **Normalised Gini (0.886):** whether the forecast ranks the months from highest to lowest like the actuals (1 = perfect order, −1 = reversed). It tells whether it spots the weak months, such as August, even when the level is off.
- **PSI:** whether the test data look like the training data (see below).

**Why a low MSE is not enough:**

- It is in USD²: it cannot be compared with a budget.
- It does not separate bias from spread: a model that always falls short and one that is right on average but swings can have the same MSE. That is why bias is reported separately.
- It does not reveal memorisation: a low MSE on train can be learnt noise. Train, CV and test have to be compared. Here, the RMSE of `z` is 0.0337 in-sample, 0.0450 in CV and 0.0416 on the recursive test: train 25 % below CV and the test at the CV level, with no strong sign of memorisation.
- It does not say whether the weak months are ranked correctly: the Gini measures that.

#### PSI

- **`revenue_usd`, train against test: 5.52.** It is driven by the trend (the test sits above almost all of train) and by the ε of the empty bins: 6 of the 10 training bins are empty in the test, and each one adds ≈ 0.69 (≈ 4.1 in total). It does not measure a change in behaviour; that is why the target is `z`.
- **`z`, train against test: 0.356.** This is the relevant one. With no real change at all, 24 months against 84 give 0.817 on average (10,000 resamples of train, `random_state=42`): the observed value sits at the **32nd percentile** of that reference. No change in growth. The usual thresholds (0.1 and 0.25) do not apply with 24 points: 99 % of the no-change samples already exceed 0.1.
- **By business line: cannot be computed.** The CSV only has `consolidated` rows; `metrics.json` reports it as `null` with the reason.

#### Band coverage

The official P10–P90 band (80 % nominal) contains the actual value in **21 of 24 months (87.5 %)**. With 24 months that is to be expected: if the band covered exactly 80 %, 21 or more months would fall inside 26 % of the time. Outside are 2024-10 (below) and 2025-08 and 2025-11 (above). The tree band covers only **15 of 24 (62.5 %)**: it is too narrow, because a forest's trees are correlated, which is why it is not the official band and is not in the chart.

### Environment

The **root** uv project (`pyproject.toml` + `uv.lock`): pandas, numpy, scikit-learn, matplotlib and, for development only, pytest. It is neither the `data/pipelines` environment (Prefect) nor the `services/api` one. Dependencies only through uv, never pip.

```bash
uv sync                                                        # creates or updates .venv at the root
uv run python -m pytest tests/pipelines/test_sales_forecast.py # from the root
uv run python scripts/train_sales_forecast.py                  # trains and writes predictions.csv and training_summary.json
uv run python scripts/evaluate_sales_forecast.py               # measures the test and writes metrics.json
uv run python scripts/plot_sales_forecast.py                   # draws forecast_test.png from predictions.csv and metrics.json
```

The chart is reproducible (Agg backend and a PNG without variable metadata: two runs give the same file). The evaluation does not refit: it reads `predictions.csv` and refuses to run if it is not the one from commit 43647cf (SHA-256 with line endings normalised to LF).

`python -m pytest`, because Windows Application Control may block `pytest.exe`. `uv run pytest tests/pipelines/` also works: that folder's `conftest.py` leaves `test_pipeline.py` out of collection without Prefect, and says so in the header.

### Why here and not in `data/process`

`data/process` is standard-library only (`AGENTS.md` §4 row), is copied into the `nexova-pipeline` image (`COPY process` and `PYTHONPATH` in `data/Dockerfile`) and is scanned by `services/job_runner/tests/test_architecture.py`, which forbids reading CSV files (`read_csv`). This folder is in no image and no other subproject's test scans it.

### What the module does

- **`load_sales(path)`:** reads the CSV and returns the 120 `consolidated` rows with a monthly index and the `revenue_usd`, `active_contracts` and `avg_contract_value_usd` columns, without changing any value. It fails (`SalesDataError`) if a column is missing, a business line is outside the brief's four, there are no `consolidated` rows, there is a null that is not allowed (see "Missing values"), a month is malformed, duplicated, missing or outside 2016-01..2025-12, or a revenue value is ≤ 0 (brief §5). `load_sales_with_report(path)` also returns the missing-value report.
- **`split_train_test(frame)`:** by date, no shuffling. Train 2016-01..2023-12 (96 months) and test 2024-01..2025-12 (24). It only accepts the complete, ordered series.
- **`yoy_log_ratio` target:** `z_t = log(y_t / y_{t-12})`. Trees cannot predict above the training maximum (1,077,508.59 USD) and two test months exceed it; `z` is stationary and stays within the training range. The forecast is rebuilt as `ŷ_t = y_{t-12} · exp(ẑ_t)`.
- **`build_features(revenue)`:** only months before `t` or the calendar of `t`: `z_lag_{1,2,3,12}`, mean and standard deviation of `z_{t-w}..z_{t-1}` for w = 3, 6 and 12, `month_sin`/`month_cos`, `is_august` and `is_jan_feb`.
- **`training_data(frame)`:** `X_train` and `y_train` from training months only, complete rows only.
- **`fit_scaler(X)`:** a `StandardScaler` fitted on `X_train` only. It does not change a tree's result (an increasing affine transform keeps each feature's order); it is used because the ticket requires it.
- **`recursive_forecast(model, history, start, horizon)`:** forecasts month by month from `start`. It drops everything in `history` from `start` onwards and builds each month's features from the 24 previous months, actual up to 2023-12 or already forecast, never from actual test values.
- **`backtest_residuals(make_model, revenue)`:** walk-forward on train only. 25 monthly origins (2020-12..2022-12); at each one it refits on the months up to the origin, forecasts recursively up to 2023-12 and keeps the `log(y/ŷ)` residual by horizon (522 residuals). It fails if the series goes past 2023-12.
- **`prediction_band(residuals)`:** the official band, P10–P90 of the residuals by horizon group (1–6, 7–12, 13–18, 19–24), which never narrows as the horizon grows. `apply_band` turns it into USD.
- **`tree_models` and `ensemble_band`:** the comparison band, P10–P90 of each forest tree's recursive path. It is not the official one: a forest's trees are correlated and their spread does not capture the whole recursion error.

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
- **Grid:** `max_depth` [1, 2, 3, 5, None] × `min_samples_leaf` [2, 4, 8] × `max_features` [1.0, 0.5, `"sqrt"`] (45 combinations), with `TimeSeriesSplit(n_splits=4, test_size=12)` over the 72 rows. The first optimum (max_depth=3) was at the edge of the grid; the grid was widened before evaluating the test. The RMSE differences between depths are within the variation between folds. Optimum with the widened grid: `max_depth=2`, `max_features=1.0`, `min_samples_leaf=2` (CV RMSE of `z` 0.0450, against 0.0566 for the fold mean).
- **Bias observed on train (not corrected):** in the backtest, the median `log(y/ŷ)` residual is close to 0 in all four groups (−0.15 % to +0.11 %); the mean is +0.78 % for h 1–6 and between −0.14 % and +0.14 % elsewhere. The h 1–6 band is asymmetric (−4.07 % / +6.13 %) because of an upper tail: in some months the actual value is well above the forecast, although the median does not shift. It is fixed as a decision before the test; the script prints the median and the mean by group.
- **`n_jobs=1` everywhere:** with threads, the forest sums its trees' predictions in an order that can vary, and the last decimal is no longer reproducible. Two runs of the script give a byte-identical `predictions.csv`.
- **No tuning after seeing the test:** features, grid and band are fixed on train. Any later change is proposed first and documented as a later change.

### How the absence of leakage is tested

`tests/pipelines/test_sales_forecast.py` (53 tests): changing revenue from month `t` onwards changes no feature up to `t`; corrupting the test period (×1000, nulls or flipped sign) changes neither `X_train`, `y_train` nor the scaler, which sees 72 rows; no feature is a CSV column. The three leakage tests were checked against leaky mutants (unshifted window, `active_contracts` as a feature, features and scaler over the whole series): each one makes the suite fail.

For the model, with a small fixed forest: corrupting the test (×1000 or nulls) changes neither the recursive forecast nor either band; the forecast reads no actual value after 2023-12; the backtest uses training months only; the band does not narrow with the horizon; two runs give identical forecasts. Mutants: a recursion that reads the actual test value makes 5 tests fail, and a band without the monotone adjustment makes the band test fail.

For the metrics: cases worked by hand (MSE, RMSE, MAE, MAPE, bias, R², normalised Gini and PSI), Gini 1 for the perfect order and −1 for the reverse one, Gini ties broken by date whatever the row order, PSI 0 for a distribution against itself and bins open at both ends; the baselines do not change when the test is corrupted. Mutants: reversing the Gini tie-break and changing the PSI empty-bin ε each make one test fail.

## Technical fit evaluation: `sales_forecast_evaluation.py`

Ticket «Evaluación técnica del modelo de predicción de ventas» (branch `feature/regression-model-eval`). It answers whether the model frozen in `43647cf` underfits, overfits or is well fitted, how stable it is when the training portion changes, and which corrective action to take. **Training data only (2018-01..2023-12): the test period is not read.** Nothing in the model changes. Report, criteria (written before computing) and later decisions: [`data/eval/evaluation_report.md`](../eval/evaluation_report.md) (in Spanish).

**Result:** mild variance overfitting, concentrated in short training windows (with 48–60 months, the training error sits at the noise floor and the validation error within 20 % of it); the action from the mapping table (dropping 4 features) does not improve validation, so the model is not changed. Recommendation: the learning curve flattens from 24 months; a prudent minimum of 36 months of history is recommended for training or retraining.

![Learning curve: training and validation RMSE of z by number of training months](../eval/sales_forecasting/learning_curve.png)

| Piece | Where |
|---|---|
| Pure logic: calendar-year folds (`TimeSeriesSplit(5, test_size=12)`), one-step cross-validation, learning curve with the windows right before each validation block, noise floor, baselines (Dummy and persistence), residual measures, diagnosis rules and the action test (circular and cross-fold versions). It receives a function that builds the unfitted model | `data/forecasting/sales_forecast_evaluation.py` |
| Script, thin layer: checks that it reproduces the grid's folds 2–5 before computing, then writes the JSON and the curve | `scripts/diagnose_sales_forecast.py` |
| Tests (chronological order of the folds, leakage, scaling inside the fold, curve windows, noise floor on a synthetic series, rules, cross-fold action) | `tests/pipelines/test_sales_forecast_evaluation.py` (59) |
| Outputs: `fit_diagnosis.json` (unrounded) and `learning_curve.png` | `data/eval/sales_forecasting/` |
| CI: both test files on Linux, on every push to the branch and on pull requests to `main` that touch the model | `.github/workflows/sales-forecast-tests.yml` |

```bash
uv run python -m pytest tests/pipelines/test_sales_forecast.py tests/pipelines/test_sales_forecast_evaluation.py -W error  # 112 tests
uv run python scripts/diagnose_sales_forecast.py  # ≈ 1.5 min; fit_diagnosis.json and learning_curve.png
```

Two runs of the script give both files byte for byte (`n_jobs=1`, fixed seeds, PNG without variable metadata).
