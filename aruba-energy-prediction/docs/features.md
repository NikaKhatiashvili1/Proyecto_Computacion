# Model Inputs and Targets (RF-02)

Built by `src/build_features.py` from the wind generation table, the
cleaned weather data and the time table.

- Output: `data/processed/wind/wind_features.csv` (generated, not in git)
- Report: `data/processed/wind/features_report.json`, which holds the
  exact column lists that the training script should read

One row per five-minute time *t*. Every input uses only information
available at *t*. The targets are the farm's output after *t*.

## Inputs: 32 columns

| Group | Columns | Meaning |
|---|---|---|
| Current state | `power_kw`, `hub_wind_ms`, `air_density_kgm3`, `island_wind_kmh` | Output, hub-height wind and air density at the farm now; median wind of all 12 stations |
| Lag features (brief: 5, 10, 15, 20 min) | `power_lag_5min` … `power_lag_20min`, plus `power_lag_30min`, `power_lag_60min` | Output 5–60 minutes ago |
| Rolling windows | `power_rolling_{mean,std,min,max}_{15,30,60}min` | Level, variability and range of output over the last 15, 30 and 60 minutes |
| Trend | `power_change_5min`, `power_change_15min` | How much output rose or fell recently |
| Wind history | `hub_wind_lag_5min`, `hub_wind_lag_15min`, `hub_wind_change_15min`, `island_wind_change_15min` | Recent change in wind at the farm and across the island |
| Wind direction | `wind_direction_sin`, `wind_direction_cos` | Farm stations' direction as a point on a circle (averaged as vectors) |
| Time of day | `time_of_day_sin`, `time_of_day_cos` | Hour and minute as a point on a circle, so 23:55 and 00:00 are neighbours |

## Targets: 4 columns

`target_power_5min`, `target_power_10min`, `target_power_15min` and
`target_power_20min` hold the farm output 5, 10, 15 and 20 minutes after
*t*. The brief requires these shifts. **The model predicts
`target_power_15min`.** `target_timestamp` (*t* + 15 min) is kept for
plots and is not an input.

## How gaps are handled

The data has three gaps with no readings (4–10 Jan, 30–31 Mar and
18–24 May 2026).

All inputs are placed on the full five-minute timeline from
`data/model/time.csv`, gaps included, before any shift is made. A lag,
window or target that reaches into a gap therefore becomes empty, and
the row is dropped (RF-02: "correctly remove null values resulting from
offsets"). No row ever joins readings from both sides of a gap.

| | Rows |
|---|---|
| Time slots with output | 105,672 |
| Dropped at the start (less than 60 min of history) | 12 |
| Dropped at the end (target not yet known) | 4 |
| Dropped around the 3 gaps (4 before + 12 after each) | 48 |
| **Rows in the feature table** | **105,608** |

## Checks

The script stops with an error if any of these fail:

1. No missing values, and timestamps are unique and sorted.
2. The row count equals an independent count of the times with complete
   history and targets.
3. Every lag and target equals the output at exactly that many minutes
   before or after (checked by lookup, row by row).
4. **Leakage test.** Every input after the middle of the timeline is
   changed, and the features are rebuilt. No input for a time before
   that point may change; if one does, it was using future information.
   The targets just before that point must change, which proves the test
   is sensitive.

The tests in `tests/test_features.py` confirm that the leakage test
catches a feature that looks one step ahead and a rolling window
centred on *t*.
