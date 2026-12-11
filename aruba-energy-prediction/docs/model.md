# Forecasting Model

How the 15-minute-ahead forecast of the Vader Piet wind farm's
output is trained, how well it works, and where it fails.

Scripts:
- `src/train_model.py` trains the models and saves
  `modelo_aruba_energia.pkl` (about 6 minutes).
- `src/evaluate_model.py` tests the saved model's strengths
  and weaknesses (about 1 minute).

Results:
- `reports/model/metrics.json`
- `reports/model/evaluation.json`
- figures `reports/figures/model_*.png`

## 1. Method

**Inputs:** the 32 inputs from `build_features.py`. These are
the output now and 5–60 minutes ago, rolling windows, recent
trend, wind, air density, wind direction and time of day (see
`features.md`).

**What the model predicts:** the *change* in output over the
next 15 minutes. The forecast is the current output plus that
change. Output barely moves in 15 minutes, so learning the
change works better than learning the level, especially for
tree models.

**Chronological split (RF-04),** never shuffled:

| Period | From | To | Rows | Used for |
|---|---|---|---|---|
| Training | 1 Sep 2025 | 8 Jun 2026 | 76,418 | Fitting the candidate models |
| Validation | 8 Jun 2026 | 6 Jul 2026 | 8,060 | Choosing the model |
| Test (last 20%) | 6 Jul 2026 | 17 Sep 2026 | 21,122 | Scoring the chosen model once |

At each boundary, the four rows whose targets (up to 20
minutes ahead) would reach into the next period are dropped.
After the model is chosen, it is retrained on training +
validation and scored once on the test period.

**Candidates,** each with fixed settings and a fixed random
seed:
- linear regression (with input scaling);
- Random Forest (100 trees, at least 20 rows per leaf, half
  the inputs per split);
- HistGradientBoosting (300 rounds, learning rate 0.05).

**Baselines:**
- *No change (persistence):* the output in 15 minutes is the
  output now.
- *Same time yesterday:* the output 24 hours before the target
  time.

**Metrics:** RMSE and R² (required by the brief), MAE, and
**skill**: how much lower the RMSE is than "no change", in %.
Because "no change" already reaches R² ≈ 0.986, R² alone says
little. The skill score is the honest measure.

## 2. Results

**Model selection (validation, 15 min ahead):**

| Model | RMSE (kW) | R² | Skill vs no change |
|---|---|---|---|
| No change | 404 | 0.988 | 0% |
| Same time yesterday | 2,214 | 0.640 | −448% |
| Linear regression | 341 | 0.991 | +16% |
| **Random Forest** | **267** | **0.995** | **+34%** |
| Gradient boosting | 273 | 0.995 | +32% |

Random Forest is chosen, with gradient boosting a close second.

**Test period, by horizon (Random Forest):**

| Horizon | Model RMSE (kW) | No change RMSE (kW) | Model R² | Skill |
|---|---|---|---|---|
| 5 min | 188 | 238 | 0.998 | +21% |
| 10 min | 258 | 352 | 0.995 | +27% |
| **15 min** | **312** | **450** | **0.993** | **+31%** |
| 20 min | 354 | 538 | 0.991 | +34% |

The model's advantage grows with the horizon, because "no
change" gets worse faster.

Figures: `model_comparison.png`, `model_test_days.png`,
`model_error_by_hour.png`.

## 3. Strengths and weaknesses

These are from `evaluate_model.py`, on the test period, 15
minutes ahead.

### The 22:00 restart

The supplied weather data restarts every day at 22:00 (as
recorded) at almost the same level: farm output 10.9 MW ± 0.13
MW, on all 365 days. This is a quirk of the simulation, not
real weather.

The model learns it from the time-of-day inputs:
- On the 219 test forecasts that cross 22:00, its error is 513
  kW against 2,229 kW for "no change" (+77%).
- This inflates the headline skill. **Without these forecasts,
  the skill is +21%, not +31%.**

We report both figures. The +21% is the one that would carry
over to real data.

### By situation (without the 22:00 restart)

| Situation | Rows | Model RMSE (kW) | No change RMSE (kW) | Skill |
|---|---|---|---|---|
| All | 20,903 | 309 | 390 | +21% |
| Low output (below the moderate alert level) | 3,646 | 263 | 291 | **+10%** |
| Normal output | 14,088 | 308 | 402 | +23% |
| High output (top 15%) | 3,169 | 361 | 432 | +17% |
| Large changes (top 5%) | 1,046 | 990 | 1,201 | +18% |
| Calm periods | 19,857 | 222 | 290 | +24% |

Figure: `model_skill_by_situation.png`.

### Strengths

- **Better than "no change" almost everywhere,** in every test week
  (skill between +11% and +30%; `model_weekly_error.png`) and
  at every hour except 18:00, where it is 5% worse (388 kW
  against 371 kW; `model_error_by_hour.png`).
- **Direction of change:** right 85% of the time when the
  output moves by more than 100 kW.
- **Unbiased:** mean error +8 kW; 52% of forecasts are too
  high.
- **Robust to measurement noise:** with 2% noise on every
  input, the skill falls only from +21% to +18%.
- **Better early warnings than "no change"** (moderate level
  9,231 kW, critical level 7,551 kW):

  | Level | Hits | Missed | False alarms | No change: hits / missed / false alarms |
  |---|---|---|---|---|
  | Moderate | 3,596 | 124 | 102 | 3,538 / 182 / 179 |
  | Critical | 1,229 | 123 | 106 | 1,213 / 139 / 139 |

  The useful part is the drops that "no change" can never
  warn about, because the output is still above the level
  now. The model warned of **88 of 182** such moderate drops
  (48%) and **54 of 139** critical drops (39%).

### Weaknesses

- **Weakest where alerts matter:** at low output the skill is
  only +10%.
- **Large, sudden changes** are still hard: RMSE about 1 MW,
  though 18% better than "no change". The largest single
  errors are about ±5.8 MW.
- **Depends heavily on time of day.** Shuffling the time
  inputs costs 120–155 kW of RMSE each, far more than any
  other input (`model_input_importance.png`). Some of this is
  the 22:00 restart, and some is the simulated data's strong
  daily cycle. Retrained without time of day, the skill falls
  from +21% to +16.5% (without the restart). On real data,
  expect results nearer this lower figure.
- **Air density is the third most used input.** In real wind
  data it would matter little. Here it probably stands in for
  the daily cycle, which is another sign of simulated data.
- **Cannot forecast below what it has seen.** The farm's
  output never fell below about 4.8 MW, and tree models
  cannot extrapolate. With a hand-made input at 500 kW and
  falling 400 kW every 5 minutes, it forecasts 674 kW (the
  trend says 0 kW). The brief's 500 kW rule (RF-06) would not
  fire. **`predict.py` must therefore alert on the lower of
  the forecast and the current output,** not on the forecast
  alone.
- **The target is derived, not measured** (see
  `wind_model.md`). The model learns how the weather data
  moves, through our power curve. Its errors against real
  SCADA data would be larger.

## 4. The model file

`modelo_aruba_energia.pkl` (repository root, about 43 MB) is
a joblib dictionary:

| Key | Content |
|---|---|
| `model` | The trained Random Forest |
| `feature_columns` | The 32 inputs, in order |
| `target`, `horizon_minutes` | `target_power_15min`, 15 |
| `predicts` | `change_in_power_kw` |
| `how_to_use` | forecast = `power_kw` + `model.predict(inputs[feature_columns])` |
| `thresholds_kw` | `dispatch_rule_kw` 500, `critical_kw` 7,550.9, `moderate_kw` 9,230.5 (P5 and P15 of training output) |
| `farm_capacity_kw` | 30,000 |
| `trained_from`, `trained_to` | Training + validation period |
| `test_scores` | The test RMSE, MAE, R² and skill |
| `sklearn_version`, `created_utc`, `notes` | For checking |

To use it:

    import joblib
    bundle = joblib.load("modelo_aruba_energia.pkl")
    forecast_kw = row["power_kw"] + bundle["model"].predict(row[bundle["feature_columns"]])

The training script reloads the file and checks that it gives
exactly the same predictions. The Random Forest predicts on
one processor core, because adding the trees' results in
parallel changes the last digits.

## 5. Tests

`tests/test_train_model.py` has 26 tests. They check:
- the split is in time order, with four rows dropped at each
  boundary;
- overlapping or empty periods are rejected;
- targets and forecasts are built from the change;
- the baselines, skill formula and alert counts;
- the same input always gives the same prediction;
- saving and reloading the model file;
- the size limit;
- the saved model file can be used;
- the 22:00 window, the error by hour and the 22:00 statistics.

Removing the boundary buffer makes 3 of them fail.

## 6. Not done yet

- Tuning the model's settings (decision 2: fixed for now).
- A version without the time-of-day inputs, as the main model
  for real data. Its results are in `evaluation.json`.
- `predict.py` and the Streamlit app.
