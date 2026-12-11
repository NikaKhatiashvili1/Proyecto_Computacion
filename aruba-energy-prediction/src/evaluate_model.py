
import pandas as pd
import numpy as np
from pathlib import Path
import json
import joblib
import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
from matplotlib import font_manager
from sklearn.base import clone
from sklearn.inspection import permutation_importance


# The supplied weather data restarts every day at 22:00 at almost the same
# level (output 10.9 ± 0.13 MW). Forecasts whose next 15 minutes cross
# 22:00 can learn this quirk of the simulation, so results are also given
# without them
RESET_HOUR = 22

# Output bands: below the moderate alert level (P15), normal, and the top 15%
HIGH_OUTPUT_PERCENTILE = 85

# Large moves: the 5% largest 15-minute changes
LARGE_CHANGE_PERCENTILE = 95

# Changes smaller than this are treated as "no clear direction"
DIRECTION_MIN_CHANGE_KW = 100

# Measurement noise added in the robustness test
NOISE_LEVELS = {"small": 0.5, "medium": 2.0}  # percent of each input's spread

IMPORTANCE_SAMPLE_ROWS = 4000
RANDOM_SEED = 42

TIME_FEATURES = ["time_of_day_sin", "time_of_day_cos"]

# Chart colours (same palette as the other scripts)
SERIES_COLOR = "#257de0"
SERIES_LIGHT_COLOR = "#9dc8f7"
PRIMARY_INK = "#191919"
SECONDARY_INK = "#666666"
GRID_COLOR = "#e7e7e7"
AXIS_COLOR = "#c2c2c2"
BASELINE_COLOR = "#9a9a9a"


def load_bundle(file_path):
    if not file_path.exists():
        raise FileNotFoundError(f"{file_path} not found. Run train_model.py first.")

    bundle = joblib.load(file_path)

    required = ["model", "feature_columns", "target", "thresholds_kw", "horizon_minutes"]
    missing = [key for key in required if key not in bundle]

    if missing:
        raise ValueError(f"Model file is missing: {missing}")

    return bundle

def load_test_rows(features_path, predictions_path):
    for path in [features_path, predictions_path]:
        if not path.exists():
            raise FileNotFoundError(f"{path} not found. Run train_model.py first.")

    features = pd.read_csv(features_path, parse_dates=["timestamp", "target_timestamp"])
    test_times = pd.read_csv(predictions_path, usecols=["timestamp"], parse_dates=["timestamp"])

    test = features[features["timestamp"].isin(test_times["timestamp"])].reset_index(drop=True)

    if len(test) != len(test_times):
        raise ValueError("Test rows do not match the saved test predictions.")

    training = features[
        features["timestamp"] + pd.Timedelta(minutes=20) < test["timestamp"].min()
    ].reset_index(drop=True)

    return training, test

def predict(model, rows, feature_columns):
    return rows["power_kw"].to_numpy() + model.predict(rows[feature_columns])

def rmse(actual, forecast):
    return float(np.sqrt(np.mean((np.asarray(forecast) - np.asarray(actual)) ** 2)))

def compare(actual, model_forecast, persistence_forecast):
    model_rmse = rmse(actual, model_forecast)
    persistence_rmse = rmse(actual, persistence_forecast)

    return {
        "rows": int(len(actual)),
        "model_rmse_kw": round(model_rmse, 1),
        "persistence_rmse_kw": round(persistence_rmse, 1),
        "skill_vs_persistence_pct": round((1 - model_rmse / persistence_rmse) * 100, 1)
    }

def crosses_reset(rows, horizon_minutes):
    # True when the forecast's next minutes include the 22:00 restart
    start = rows["timestamp"]
    end = start + pd.Timedelta(minutes=horizon_minutes)
    reset = start.dt.normalize() + pd.Timedelta(hours=RESET_HOUR)

    return ((start < reset) & (end >= reset)).to_numpy()

def evaluate_segments(test, actual, forecast, persistence, horizon_minutes, thresholds):
    reset = crosses_reset(test, horizon_minutes)
    normal = ~reset
    change = actual - persistence

    segments = {
        "all_test_rows": compare(actual, forecast, persistence),
        "without_22h_reset": compare(actual[normal], forecast[normal], persistence[normal]),
        "only_22h_reset": compare(actual[reset], forecast[reset], persistence[reset])
    }

    # By output level, without the reset rows
    high_level = np.percentile(test["power_kw"], HIGH_OUTPUT_PERCENTILE)
    bands = {
        "low_output_below_moderate_alert": test["power_kw"].to_numpy() < thresholds["moderate_kw"],
        "normal_output": (
            (test["power_kw"].to_numpy() >= thresholds["moderate_kw"])
            & (test["power_kw"].to_numpy() < high_level)
        ),
        "high_output_top_15pct": test["power_kw"].to_numpy() >= high_level
    }

    segments["by_output_level"] = {
        name: compare(actual[band & normal], forecast[band & normal], persistence[band & normal])
        for name, band in bands.items()
    }

    # Large moves versus calm periods, without the reset rows
    large_change = np.abs(change) >= np.percentile(np.abs(change[normal]), LARGE_CHANGE_PERCENTILE)

    segments["large_changes_top_5pct"] = compare(
        actual[large_change & normal], forecast[large_change & normal], persistence[large_change & normal]
    )
    segments["calm_periods"] = compare(
        actual[~large_change & normal], forecast[~large_change & normal], persistence[~large_change & normal]
    )

    return segments, normal

def evaluate_restart(rows, horizon_minutes):
    # Describe the daily 22:00 restart of the weather data, on every row
    # (training and test): how steady the output is right after it, how
    # large the jump is, and how much of the jump the current output
    # explains
    target = f"target_power_{horizon_minutes}min"
    reset_time = pd.Timedelta(hours=RESET_HOUR)
    time_of_day = rows["timestamp"] - rows["timestamp"].dt.normalize()

    after = rows.loc[time_of_day == reset_time, "power_kw"]
    before = rows[time_of_day == reset_time - pd.Timedelta(minutes=horizon_minutes)]
    jump = before[target] - before["power_kw"]
    normal_change = (rows[target] - rows["power_kw"]).abs()

    slope, intercept = np.polyfit(before["power_kw"], jump, 1)
    explained = 1 - np.var(jump - (slope * before["power_kw"] + intercept)) / np.var(jump)

    return {
        "days": int(len(after)),
        "output_at_22h_mean_kw": round(float(after.mean()), 1),
        "output_at_22h_std_kw": round(float(after.std()), 1),
        "output_all_times_mean_kw": round(float(rows["power_kw"].mean()), 1),
        "output_all_times_std_kw": round(float(rows["power_kw"].std()), 1),
        "mean_size_of_jump_kw": round(float(jump.abs().mean()), 1),
        "mean_size_of_normal_change_kw": round(float(normal_change.mean()), 1),
        "share_of_jump_explained_by_current_output": round(float(explained), 3)
    }

def evaluate_by_hour(test, actual, forecast, persistence, horizon_minutes):
    hour = (test["timestamp"] + pd.Timedelta(minutes=horizon_minutes)).dt.hour.to_numpy()
    results = {}

    for value in range(24):
        mask = hour == value

        if mask.any():
            results[f"{value:02d}:00"] = compare(actual[mask], forecast[mask], persistence[mask])

    return results

def evaluate_direction_and_bias(actual, forecast, persistence, normal):
    actual_change = (actual - persistence)[normal]
    predicted_change = (forecast - persistence)[normal]
    clear = np.abs(actual_change) >= DIRECTION_MIN_CHANGE_KW

    correct = np.sign(actual_change[clear]) == np.sign(predicted_change[clear])
    error = (forecast - actual)[normal]

    return {
        "direction_of_change_correct_pct": round(float(correct.mean() * 100), 1),
        "rows_with_clear_change": int(clear.sum()),
        "mean_error_kw": round(float(error.mean()), 1),
        "share_of_forecasts_too_high_pct": round(float((error > 0).mean() * 100), 1),
        "largest_overforecast_kw": round(float(error.max()), 1),
        "largest_underforecast_kw": round(float(error.min()), 1)
    }

def evaluate_weekly(test, actual, forecast, persistence, normal):
    week = test["timestamp"].dt.tz_localize(None).dt.to_period("W").astype(str)
    rows = []

    for name in sorted(week[normal].unique()):
        mask = (week == name).to_numpy() & normal
        result = compare(actual[mask], forecast[mask], persistence[mask])
        rows.append({"week": name, **result})

    return rows

def evaluate_alerts(actual, forecast, persistence, thresholds, normal):
    results = {}

    for level in ["moderate_kw", "critical_kw"]:
        threshold = thresholds[level]
        actual_alert = actual < threshold

        def counts(predicted_alert):
            hits = int((predicted_alert & actual_alert).sum())
            missed = int((~predicted_alert & actual_alert).sum())
            false_alarms = int((predicted_alert & ~actual_alert).sum())

            return {"hits": hits, "missed": missed, "false_alarms": false_alarms}

        model_alert = forecast < threshold
        persistence_alert = persistence < threshold

        # Drops the model warned about but "no change" did not: the real
        # value of a forecast for an early warning system
        new_drops = actual_alert & (persistence >= threshold)

        results[level] = {
            "threshold_kw": threshold,
            "model": counts(model_alert),
            "persistence": counts(persistence_alert),
            "new_drops_below_level": int(new_drops.sum()),
            "new_drops_warned_by_model": int((new_drops & model_alert).sum()),
            "new_drops_warned_without_22h_reset": int((new_drops & model_alert & normal).sum()),
            "new_drops_without_22h_reset": int((new_drops & normal).sum())
        }

    return results

def evaluate_noise(model, test, feature_columns, actual, persistence, normal):
    # How much worse the forecast gets when the inputs are slightly wrong,
    # as they would be with real sensors
    rng = np.random.default_rng(RANDOM_SEED)
    spread = test[feature_columns].std()
    results = {"no_noise": compare(actual[normal], predict(model, test, feature_columns)[normal], persistence[normal])}

    for name, percent in NOISE_LEVELS.items():
        noisy = test.copy()
        noise = rng.normal(0, 1, size=(len(test), len(feature_columns))) * spread.to_numpy() * percent / 100
        noisy[feature_columns] = noisy[feature_columns] + noise

        # "No change" also sees the noisy current output
        noisy_persistence = noisy["power_kw"].to_numpy()
        forecast = predict(model, noisy, feature_columns)

        results[f"{name}_noise_{percent}pct"] = compare(actual[normal], forecast[normal], noisy_persistence[normal])

    return results

def evaluate_without_time_features(bundle, training, test, actual, persistence, normal):
    # Retrain the same model without the time of day. It can then no
    # longer know when the 22:00 restart happens, which shows how much of
    # the skill comes from that quirk
    columns = [column for column in bundle["feature_columns"] if column not in TIME_FEATURES]
    model = clone(bundle["model"])

    if "n_jobs" in model.get_params():
        model.set_params(n_jobs=-1)

    model.fit(training[columns], training[bundle["target"]] - training["power_kw"])

    if "n_jobs" in model.get_params():
        model.set_params(n_jobs=1)

    forecast = predict(model, test, columns)

    return {
        "all_test_rows": compare(actual, forecast, persistence),
        "without_22h_reset": compare(actual[normal], forecast[normal], persistence[normal])
    }

def evaluate_importance(model, test, feature_columns, normal):
    # Permutation importance: shuffle one input at a time and measure how
    # much worse the forecast gets. Without the reset rows
    sample = test[normal].sample(IMPORTANCE_SAMPLE_ROWS, random_state=RANDOM_SEED)
    target_change = sample["target"] - sample["power_kw"]

    result = permutation_importance(
        model,
        sample[feature_columns],
        target_change,
        scoring="neg_root_mean_squared_error",
        n_repeats=3,
        random_state=RANDOM_SEED
    )

    importance = pd.Series(result.importances_mean, index=feature_columns)

    return importance.sort_values(ascending=False).round(2)

def evaluate_out_of_range(model, test, feature_columns):
    # Inputs never seen in training: the farm's output never fell below
    # about 4.7 MW. A steady drop is extended below that range
    template = test[feature_columns].median()
    scenarios = {}

    for level_kw in [6000, 3000, 1000, 500]:
        row = template.copy()
        falling = 400

        row["power_kw"] = level_kw
        for minutes in [5, 10, 15, 20, 30, 60]:
            row[f"power_lag_{minutes}min"] = level_kw + falling * minutes / 5
        for minutes in [15, 30, 60]:
            window = [level_kw + falling * step for step in range(minutes // 5)]
            row[f"power_rolling_mean_{minutes}min"] = np.mean(window)
            row[f"power_rolling_std_{minutes}min"] = np.std(window, ddof=1)
            row[f"power_rolling_min_{minutes}min"] = min(window)
            row[f"power_rolling_max_{minutes}min"] = max(window)
        row["power_change_5min"] = -falling
        row["power_change_15min"] = -3 * falling

        frame = pd.DataFrame([row])
        predicted = float(level_kw + model.predict(frame[feature_columns])[0])

        scenarios[f"output_{level_kw}_kw_falling_400_kw_per_5min"] = {
            "predicted_kw_in_15_min": round(predicted, 1),
            "trend_continued_kw": level_kw - 3 * falling,
            "physically_possible": bool(0 <= predicted <= 30000)
        }

    return scenarios

def export_json(data, output_path):
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with open(output_path, "w", encoding="utf-8") as file:
        json.dump(data, file, indent=4)

def choose_font():
    installed_fonts = {font.name for font in font_manager.fontManager.ttflist}

    for font in ["Segoe UI", "Helvetica", "Arial"]:
        if font in installed_fonts:
            return font

    return "DejaVu Sans"

def apply_chart_style():
    plt.rcParams.update({
        "font.family": choose_font(),
        "font.size": 10,
        "text.color": PRIMARY_INK,
        "axes.labelcolor": SECONDARY_INK,
        "axes.edgecolor": AXIS_COLOR,
        "axes.linewidth": 0.8,
        "axes.grid": True,
        "axes.axisbelow": True,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.titlesize": 11,
        "axes.titlecolor": PRIMARY_INK,
        "grid.color": GRID_COLOR,
        "grid.linewidth": 0.8,
        "xtick.color": SECONDARY_INK,
        "ytick.color": SECONDARY_INK,
        "figure.facecolor": "white",
        "savefig.facecolor": "white",
        "savefig.dpi": 150,
        "savefig.bbox": "tight"
    })

def save_figure(fig, output_path):
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path)
    plt.close(fig)

def plot_skill_by_situation(segments, output_path):
    labels = {
        "all_test_rows": "All test rows",
        "without_22h_reset": "Without 22:00 restart",
        "only_22h_reset": "Only 22:00 restart",
        "low_output_below_moderate_alert": "Low output (< P15)",
        "normal_output": "Normal output",
        "high_output_top_15pct": "High output (top 15%)",
        "large_changes_top_5pct": "Large changes (top 5%)",
        "calm_periods": "Calm periods"
    }

    flat = {
        **{key: segments[key] for key in ["all_test_rows", "without_22h_reset", "only_22h_reset"]},
        **segments["by_output_level"],
        "large_changes_top_5pct": segments["large_changes_top_5pct"],
        "calm_periods": segments["calm_periods"]
    }

    names = list(flat)
    model = [flat[name]["model_rmse_kw"] for name in names]
    persistence = [flat[name]["persistence_rmse_kw"] for name in names]
    positions = np.arange(len(names))

    fig, ax = plt.subplots(figsize=(11, 5))
    ax.barh(positions - 0.2, persistence, height=0.4, color=BASELINE_COLOR, label="No change (persistence)")
    bars = ax.barh(positions + 0.2, model, height=0.4, color=SERIES_COLOR, label="Model")
    ax.bar_label(
        bars,
        labels=[f"{flat[name]['skill_vs_persistence_pct']:+.0f}%" for name in names],
        padding=3, fontsize=9, color=SERIES_COLOR
    )

    ax.set_yticks(positions)
    ax.set_yticklabels([labels[name] for name in names])
    ax.invert_yaxis()
    ax.set_xlabel("RMSE (kW), 15 min ahead, test period. Label: model improvement over no change")
    ax.legend(loc="lower right", frameon=False)
    ax.margins(x=0.12)

    fig.suptitle("Where the model helps: error by situation", x=0.01, ha="left", fontsize=13, fontweight="bold")
    fig.tight_layout()

    save_figure(fig, output_path)

def plot_importance(importance, output_path, top=12):
    top_inputs = importance.head(top)[::-1]

    fig, ax = plt.subplots(figsize=(10, 5))
    ax.barh(top_inputs.index, top_inputs.values, color=SERIES_COLOR)
    ax.set_xlabel("Increase in RMSE (kW) when the input is shuffled")

    fig.suptitle("Which inputs the model relies on (top 12)", x=0.01, ha="left", fontsize=13, fontweight="bold")
    fig.tight_layout()

    save_figure(fig, output_path)

def plot_weekly(weekly, output_path):
    frame = pd.DataFrame(weekly)
    weeks = range(len(frame))

    fig, ax = plt.subplots(figsize=(11, 4.5))
    ax.plot(weeks, frame["persistence_rmse_kw"], color=BASELINE_COLOR, linestyle="--", marker="o",
            markersize=3, label="No change (persistence)")
    ax.plot(weeks, frame["model_rmse_kw"], color=SERIES_COLOR, marker="o", markersize=3, label="Model")

    ax.set_xticks(list(weeks))
    ax.set_xticklabels([week.split("/")[0][5:] for week in frame["week"]], rotation=45, ha="right")
    ax.set_xlabel("Week starting (month-day), 2026")
    ax.set_ylabel("RMSE (kW), without 22:00 restart")
    ax.set_ylim(0, frame["persistence_rmse_kw"].max() * 1.2)
    ax.legend(loc="upper left", frameon=False)

    fig.suptitle("Is the model stable over the test period?", x=0.01, ha="left", fontsize=13, fontweight="bold")
    fig.tight_layout()

    save_figure(fig, output_path)


project_root = Path(__file__).resolve().parent.parent
repository_root = project_root.parent

model_path = repository_root / "modelo_aruba_energia.pkl"
features_path = project_root / "data/processed/wind/wind_features.csv"
predictions_path = project_root / "data/processed/wind/test_predictions.csv"
figures_dir = project_root / "reports/figures"

# Load the saved model and the test period
bundle = load_bundle(model_path)
training_rows, test_rows = load_test_rows(features_path, predictions_path)

feature_columns = bundle["feature_columns"]
test_rows["target"] = test_rows[bundle["target"]]
training_rows["target"] = training_rows[bundle["target"]]

actual = test_rows["target"].to_numpy()
persistence = test_rows["power_kw"].to_numpy()
forecast = predict(bundle["model"], test_rows, feature_columns)

# Accuracy in different situations
segments, normal = evaluate_segments(
    test_rows, actual, forecast, persistence, bundle["horizon_minutes"], bundle["thresholds_kw"]
)

restart = evaluate_restart(pd.concat([training_rows, test_rows]), bundle["horizon_minutes"])

evaluation = {
    "model": bundle["model_name"],
    "note": (
        f"Every day at 22:00 the supplied weather data restarts at almost the same level "
        f"(output {restart['output_at_22h_mean_kw'] / 1000:.1f} ± "
        f"{restart['output_at_22h_std_kw'] / 1000:.2f} MW on {restart['days']} days). "
        f"This is a quirk of the simulated data. Results 'without_22h_reset' leave out "
        f"the forecasts that cross 22:00."
    ),
    "restart_22h": restart,
    "segments": segments,
    "by_hour_of_target": evaluate_by_hour(
        test_rows, actual, forecast, persistence, bundle["horizon_minutes"]
    ),
    "direction_and_bias": evaluate_direction_and_bias(actual, forecast, persistence, normal),
    "alerts": evaluate_alerts(actual, forecast, persistence, bundle["thresholds_kw"], normal),
    "noise_robustness": evaluate_noise(bundle["model"], test_rows, feature_columns, actual, persistence, normal),
    "without_time_of_day_inputs": evaluate_without_time_features(
        bundle, training_rows, test_rows, actual, persistence, normal
    ),
    "out_of_range_inputs": evaluate_out_of_range(bundle["model"], test_rows, feature_columns),
    "weekly": evaluate_weekly(test_rows, actual, forecast, persistence, normal)
}

importance = evaluate_importance(bundle["model"], test_rows, feature_columns, normal)
evaluation["input_importance_rmse_increase_kw"] = importance.to_dict()

export_json(evaluation, project_root / "reports/model/evaluation.json")

# Figures
apply_chart_style()

plot_skill_by_situation(segments, figures_dir / "model_skill_by_situation.png")
plot_importance(importance, figures_dir / "model_input_importance.png")
plot_weekly(evaluation["weekly"], figures_dir / "model_weekly_error.png")

print("Model evaluated successfully. Evaluation report and figures exported.")
