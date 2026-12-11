
import pandas as pd
import numpy as np
from pathlib import Path
from datetime import datetime, timezone
import json
import joblib
import sklearn
import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
from matplotlib import font_manager
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.linear_model import LinearRegression
from sklearn.ensemble import RandomForestRegressor, HistGradientBoostingRegressor
from sklearn.metrics import mean_squared_error, mean_absolute_error, r2_score


# Chronological split (RF-04): the last 20% of the period is the test
# set; the last four weeks before it are used to choose the model
TEST_SHARE = 0.20
VALIDATION_DAYS = 28

# Rows whose targets (up to 20 min ahead) would reach into the next
# period are dropped at each boundary
LONGEST_HORIZON = pd.Timedelta(minutes=20)

MAIN_HORIZON_MINUTES = 15
RANDOM_SEED = 42

FARM_CAPACITY_KW = 30000

# Alert levels: percentiles of the farm's output in the training period
# (RF-03), plus the brief's fixed dispatch rule (RF-06)
MODERATE_PERCENTILE = 15
CRITICAL_PERCENTILE = 5
DISPATCH_RULE_KW = 500

# GitHub refuses files over 100 MB
MAX_MODEL_FILE_MB = 90

MODEL_FILE_NAME = "modelo_aruba_energia.pkl"

# Chart colours (same palette as the other scripts)
SERIES_COLOR = "#257de0"
SERIES_LIGHT_COLOR = "#9dc8f7"
PRIMARY_INK = "#191919"
SECONDARY_INK = "#666666"
GRID_COLOR = "#e7e7e7"
AXIS_COLOR = "#c2c2c2"
BASELINE_COLOR = "#9a9a9a"
ALERT_COLOR = "#ec4647"


def make_models():
    # Fixed settings and a fixed seed, so every run gives the same model
    return {
        "linear_regression": make_pipeline(StandardScaler(), LinearRegression()),
        "random_forest": RandomForestRegressor(
            n_estimators=100,
            min_samples_leaf=20,
            max_features=0.5,
            n_jobs=-1,
            random_state=RANDOM_SEED
        ),
        "gradient_boosting": HistGradientBoostingRegressor(
            max_iter=300,
            learning_rate=0.05,
            max_leaf_nodes=31,
            early_stopping=False,
            random_state=RANDOM_SEED
        )
    }

def load_features(features_path, report_path):
    for path in [features_path, report_path]:
        if not path.exists():
            raise FileNotFoundError(f"{path} not found. Run build_features.py first.")

    with open(report_path, encoding="utf-8") as file:
        report = json.load(file)

    features = pd.read_csv(features_path, parse_dates=["timestamp", "target_timestamp"])

    missing = set(report["feature_columns"] + report["target_columns"]) - set(features.columns)

    if missing:
        raise ValueError(f"Feature table is missing columns: {sorted(missing)}")

    return features, report["feature_columns"], report["target_columns"]

def load_power_by_time(file_path):
    if not file_path.exists():
        raise FileNotFoundError(f"{file_path} not found. Run build_wind_power.py first.")

    generation = pd.read_csv(file_path, usecols=["timestamp", "power_kw"], parse_dates=["timestamp"])

    return generation.set_index("timestamp")["power_kw"]

def horizon_of(target_column):
    # "target_power_15min" -> 15
    return int(target_column.split("_")[-1].replace("min", ""))

def split_chronologically(features):
    timestamps = features["timestamp"]

    test_start = timestamps.iloc[int(len(features) * (1 - TEST_SHARE))]
    validation_start = test_start - pd.Timedelta(days=VALIDATION_DAYS)

    # A row belongs to a period only if its targets end before the next
    # period starts
    target_end = timestamps + LONGEST_HORIZON

    periods = {
        "train": features[target_end < validation_start],
        "validation": features[(timestamps >= validation_start) & (target_end < test_start)],
        "train_and_validation": features[target_end < test_start],
        "test": features[timestamps >= test_start]
    }

    return periods, validation_start, test_start

def check_split(periods, validation_start, test_start):
    train = periods["train"]["timestamp"]
    validation = periods["validation"]["timestamp"]
    test = periods["test"]["timestamp"]

    if not (train.max() < validation.min() and validation.max() < test.min()):
        raise ValueError("Periods overlap or are out of order.")

    if (train + LONGEST_HORIZON).max() >= validation_start:
        raise ValueError("Training targets reach into the validation period.")

    if (periods["train_and_validation"]["timestamp"] + LONGEST_HORIZON).max() >= test_start:
        raise ValueError("Training targets reach into the test period.")

    for name, period in periods.items():
        if period.empty:
            raise ValueError(f"The {name} period is empty.")

def fit(model, period, feature_columns, target_column):
    model.fit(period[feature_columns], change_target(period, target_column))

    # Train on all processor cores, but predict on one: in parallel the
    # trees' results are added in a varying order, which changes the last
    # digits (about 1e-12 kW) and breaks "same input, same output"
    if "n_jobs" in model.get_params():
        model.set_params(n_jobs=1)

    return model

def change_target(period, target_column):
    # The models learn how much the output will change
    return period[target_column] - period["power_kw"]

def predict_power(model, period, feature_columns):
    return period["power_kw"].to_numpy() + model.predict(period[feature_columns])

def yesterday_baseline(period, horizon_minutes, power_by_time):
    # Output at the same time of day, one day before the target time
    lookup_times = period["timestamp"] + pd.Timedelta(minutes=horizon_minutes) - pd.Timedelta(days=1)
    values = power_by_time.reindex(lookup_times).to_numpy()

    if np.isnan(values).any():
        raise ValueError("Same-time-yesterday baseline has missing values.")

    return values

def score(actual, predicted, persistence_rmse=None):
    rmse = float(np.sqrt(mean_squared_error(actual, predicted)))

    scores = {
        "rmse_kw": round(rmse, 2),
        "mae_kw": round(float(mean_absolute_error(actual, predicted)), 2),
        "r2": round(float(r2_score(actual, predicted)), 5)
    }

    # Skill: how much lower the error is than "no change"
    if persistence_rmse is not None:
        scores["skill_vs_persistence_pct"] = round((1 - rmse / persistence_rmse) * 100, 2)

    return scores

def score_baselines(period, target_column, power_by_time):
    actual = period[target_column].to_numpy()
    persistence = period["power_kw"].to_numpy()
    yesterday = yesterday_baseline(period, horizon_of(target_column), power_by_time)

    # Unrounded, so the skill scores are exact
    persistence_rmse = float(np.sqrt(mean_squared_error(actual, persistence)))

    return {
        "persistence": {**score(actual, persistence), "skill_vs_persistence_pct": 0.0},
        "same_time_yesterday": score(actual, yesterday, persistence_rmse)
    }, persistence_rmse

def choose_model(periods, feature_columns, target_column, power_by_time):
    train = periods["train"]
    validation = periods["validation"]

    results, persistence_rmse = score_baselines(validation, target_column, power_by_time)

    for name, model in make_models().items():
        fit(model, train, feature_columns, target_column)
        predicted = predict_power(model, validation, feature_columns)

        results[name] = score(validation[target_column], predicted, persistence_rmse)

    model_names = list(make_models())
    best = min(model_names, key=lambda name: results[name]["rmse_kw"])

    return best, results

def train_and_test(model_name, periods, feature_columns, target_column, power_by_time):
    # Retrain the chosen model on all data before the test period, then
    # score it once on the test period
    model = make_models()[model_name]
    fit_data = periods["train_and_validation"]
    test = periods["test"]

    fit(model, fit_data, feature_columns, target_column)
    predicted = predict_power(model, test, feature_columns)

    results, persistence_rmse = score_baselines(test, target_column, power_by_time)
    results[model_name] = score(test[target_column], predicted, persistence_rmse)

    return model, predicted, results

def alert_thresholds(fit_data):
    power = fit_data["power_kw"]

    return {
        "dispatch_rule_kw": DISPATCH_RULE_KW,
        "critical_kw": round(float(np.percentile(power, CRITICAL_PERCENTILE)), 1),
        "moderate_kw": round(float(np.percentile(power, MODERATE_PERCENTILE)), 1)
    }

def evaluate_alerts(actual, forecasts, thresholds):
    # For each alert level: how often a forecast below the level matched
    # an actual value below the level 15 minutes later
    evaluation = {}

    for level, threshold in thresholds.items():
        actual_alert = actual < threshold
        evaluation[level] = {"threshold_kw": threshold, "actual_alerts": int(actual_alert.sum())}

        for name, forecast in forecasts.items():
            predicted_alert = forecast < threshold
            hits = int((predicted_alert & actual_alert).sum())
            false_alarms = int((predicted_alert & ~actual_alert).sum())
            missed = int((~predicted_alert & actual_alert).sum())

            evaluation[level][name] = {
                "hits": hits,
                "false_alarms": false_alarms,
                "missed": missed,
                "hit_rate_pct": round(hits / (hits + missed) * 100, 1) if hits + missed else None,
                "false_alarm_share_pct": (
                    round(false_alarms / (hits + false_alarms) * 100, 1)
                    if hits + false_alarms else None
                )
            }

    return evaluation

def build_bundle(model, model_name, feature_columns, target_column, thresholds, fit_data, test_scores):
    return {
        "model": model,
        "model_name": model_name,
        "feature_columns": feature_columns,
        "target": target_column,
        "horizon_minutes": MAIN_HORIZON_MINUTES,
        "predicts": "change_in_power_kw",
        "how_to_use": (
            "predicted_power_kw = power_kw + model.predict(inputs[feature_columns]); "
            "inputs are one row per time with the columns in feature_columns"
        ),
        "thresholds_kw": thresholds,
        "farm_capacity_kw": FARM_CAPACITY_KW,
        "trained_from": str(fit_data["timestamp"].min()),
        "trained_to": str(fit_data["timestamp"].max()),
        "test_scores": test_scores,
        "sklearn_version": sklearn.__version__,
        "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "notes": (
            "Target is the Vader Piet wind farm output derived from the weather "
            "data with the V90-3.0 power curve (docs/wind_model.md), not measured output."
        )
    }

def export_model(bundle, output_path, test, expected_predictions):
    joblib.dump(bundle, output_path)

    size_mb = output_path.stat().st_size / 1e6

    if size_mb > MAX_MODEL_FILE_MB:
        raise ValueError(f"Model file is {size_mb:.0f} MB, too large for GitHub.")

    # Reload and confirm the saved model predicts exactly the same
    reloaded = joblib.load(output_path)
    reloaded_predictions = (
        test["power_kw"].to_numpy()
        + reloaded["model"].predict(test[reloaded["feature_columns"]])
    )

    if not np.array_equal(reloaded_predictions, expected_predictions):
        raise ValueError("Reloaded model gives different predictions.")

    return round(size_mb, 2)

def export_test_predictions(test, target_column, predicted, power_by_time, thresholds, output_path):
    table = pd.DataFrame({
        "timestamp": test["timestamp"],
        "target_timestamp": test["target_timestamp"],
        "power_kw_now": test["power_kw"],
        "actual_kw": test[target_column],
        "predicted_kw": predicted,
        "persistence_kw": test["power_kw"],
        "same_time_yesterday_kw": yesterday_baseline(test, MAIN_HORIZON_MINUTES, power_by_time),
        "hub_wind_ms": test["hub_wind_ms"]
    })
    table["error_kw"] = table["predicted_kw"] - table["actual_kw"]
    table["predicted_moderate_alert"] = table["predicted_kw"] < thresholds["moderate_kw"]
    table["actual_moderate_alert"] = table["actual_kw"] < thresholds["moderate_kw"]

    numeric_columns = table.select_dtypes("number").columns
    table[numeric_columns] = table[numeric_columns].round(3)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    table.to_csv(output_path, index=False)

    return table

def export_metrics(metrics, output_path):
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with open(output_path, "w", encoding="utf-8") as file:
        json.dump(metrics, file, indent=4)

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

def add_title(fig, title):
    fig.suptitle(title, x=0.01, ha="left", fontsize=13, fontweight="bold")

def plot_test_days(predictions, model_name, output_path):
    # The first two full days of the test period
    start = predictions["target_timestamp"].dt.normalize().iloc[0] + pd.Timedelta(days=1)
    window = predictions[
        (predictions["target_timestamp"] >= start)
        & (predictions["target_timestamp"] < start + pd.Timedelta(days=2))
    ]

    fig, ax = plt.subplots(figsize=(11, 4.5))

    ax.plot(window["target_timestamp"], window["actual_kw"] / 1000,
            color=PRIMARY_INK, linewidth=1.6, label="Actual (derived) output")
    ax.plot(window["target_timestamp"], window["persistence_kw"] / 1000,
            color=BASELINE_COLOR, linewidth=1, linestyle="--", label="No change (persistence)")
    ax.plot(window["target_timestamp"], window["predicted_kw"] / 1000,
            color=SERIES_COLOR, linewidth=1.4, label=f"Model ({model_name.replace('_', ' ')})")

    ax.set_ylabel("Farm output 15 min ahead (MW)")
    ax.legend(loc="upper right", frameon=False, ncols=3)
    ax.margins(x=0)

    add_title(fig, "15-minute-ahead forecast, two days of the test period")
    fig.tight_layout()

    save_figure(fig, output_path)

def plot_error_by_hour(predictions, model_name, output_path):
    hour = predictions["target_timestamp"].dt.hour

    def rmse_by_hour(forecast_column):
        squared = (predictions[forecast_column] - predictions["actual_kw"]) ** 2
        return np.sqrt(squared.groupby(hour).mean())

    model_rmse = rmse_by_hour("predicted_kw")
    persistence_rmse = rmse_by_hour("persistence_kw")

    fig, ax = plt.subplots(figsize=(10, 4.5))
    ax.plot(persistence_rmse.index, persistence_rmse, color=BASELINE_COLOR,
            linewidth=1.6, linestyle="--", marker="o", markersize=3, label="No change (persistence)")
    ax.plot(model_rmse.index, model_rmse, color=SERIES_COLOR,
            linewidth=2, marker="o", markersize=3, label=f"Model ({model_name.replace('_', ' ')})")

    ax.set_xticks(range(0, 24, 2))
    ax.set_xticklabels([f"{h:02d}:00" for h in range(0, 24, 2)])
    ax.set_xlabel("Hour of the target time, as recorded")
    ax.set_ylabel("RMSE (kW)")
    ax.legend(loc="upper left", frameon=False)

    add_title(fig, "Forecast error by hour of day, test period")
    fig.tight_layout()

    save_figure(fig, output_path)

def plot_model_comparison(validation_results, horizon_results, model_name, output_path):
    fig, (left, right) = plt.subplots(1, 2, figsize=(12, 4.5))

    # Left: model selection on the validation period
    names = list(validation_results)
    values = [validation_results[name]["rmse_kw"] for name in names]
    colors = [SERIES_COLOR if name == model_name else
              BASELINE_COLOR if name in ["persistence", "same_time_yesterday"] else SERIES_LIGHT_COLOR
              for name in names]

    bars = left.barh([name.replace("_", " ") for name in names], values, color=colors)
    left.bar_label(bars, labels=[f"{value:,.0f}" for value in values], padding=3, fontsize=9)
    left.invert_yaxis()
    left.set_xlabel("RMSE (kW), validation period, 15 min ahead")
    left.set_title("Model selection", loc="left")
    left.margins(x=0.15)

    # Right: test error by horizon
    horizons = sorted(horizon_results)
    model_rmse = [horizon_results[h][model_name]["rmse_kw"] for h in horizons]
    persistence_rmse = [horizon_results[h]["persistence"]["rmse_kw"] for h in horizons]

    right.plot(horizons, persistence_rmse, color=BASELINE_COLOR, linestyle="--",
               marker="o", label="No change (persistence)")
    right.plot(horizons, model_rmse, color=SERIES_COLOR, marker="o",
               label=f"Model ({model_name.replace('_', ' ')})")
    right.set_xticks(horizons)
    right.set_xticklabels([f"+{h} min" for h in horizons])
    right.set_ylabel("RMSE (kW), test period")
    right.set_ylim(0, max(persistence_rmse) * 1.15)
    right.set_title("Error by forecast horizon", loc="left")
    right.legend(loc="upper left", frameon=False)

    add_title(fig, "Model selection and test error")
    fig.tight_layout()

    save_figure(fig, output_path)


project_root = Path(__file__).resolve().parent.parent
repository_root = project_root.parent

features_path = project_root / "data/processed/wind/wind_features.csv"
features_report_path = project_root / "data/processed/wind/features_report.json"
generation_path = project_root / "data/processed/wind/vader_piet_power.csv"
figures_dir = project_root / "reports/figures"

# Load the inputs and targets built by build_features.py
feature_table, feature_columns, target_columns = load_features(features_path, features_report_path)
power_by_time = load_power_by_time(generation_path)

main_target = f"target_power_{MAIN_HORIZON_MINUTES}min"

if main_target not in target_columns:
    raise ValueError(f"{main_target} is not in the feature table.")

# Chronological split, with a buffer at each boundary
periods, validation_start, test_start = split_chronologically(feature_table)
check_split(periods, validation_start, test_start)

# Choose the model on the validation period
chosen_model, validation_results = choose_model(
    periods, feature_columns, main_target, power_by_time
)

# Retrain the chosen model on everything before the test period and
# score it once on the test period, for every horizon
horizon_results = {}

for target_column in target_columns:
    model, predicted, results = train_and_test(
        chosen_model, periods, feature_columns, target_column, power_by_time
    )
    horizon_results[horizon_of(target_column)] = results

    if target_column == main_target:
        main_model = model
        main_predictions = predicted

# Alert levels from the training period, checked on the test period
fit_data = periods["train_and_validation"]
test = periods["test"]
thresholds = alert_thresholds(fit_data)

alert_results = evaluate_alerts(
    test[main_target].to_numpy(),
    {
        "model": main_predictions,
        "persistence": test["power_kw"].to_numpy()
    },
    thresholds
)

# Export the model bundle to the repository root (RF-05)
test_scores = horizon_results[MAIN_HORIZON_MINUTES][chosen_model]
bundle = build_bundle(
    main_model, chosen_model, feature_columns, main_target, thresholds, fit_data, test_scores
)
model_size_mb = export_model(bundle, repository_root / MODEL_FILE_NAME, test, main_predictions)

# Predictions and metrics for the report and the application
test_predictions = export_test_predictions(
    test, main_target, main_predictions, power_by_time, thresholds,
    project_root / "data/processed/wind/test_predictions.csv"
)

export_metrics(
    {
        "split": {
            "train": [str(periods["train"]["timestamp"].min()), str(periods["train"]["timestamp"].max())],
            "validation": [str(periods["validation"]["timestamp"].min()), str(periods["validation"]["timestamp"].max())],
            "test": [str(test["timestamp"].min()), str(test["timestamp"].max())],
            "rows": {name: len(period) for name, period in periods.items()}
        },
        "target": "change in output over the horizon; predicted output = current output + predicted change",
        "chosen_model": chosen_model,
        "validation_15min": validation_results,
        "test_by_horizon_min": {str(h): r for h, r in sorted(horizon_results.items())},
        "alert_thresholds_kw": thresholds,
        "alerts_test_15min": alert_results,
        "model_file_mb": model_size_mb
    },
    project_root / "reports/model/metrics.json"
)

# Figures
apply_chart_style()

plot_test_days(test_predictions, chosen_model, figures_dir / "model_test_days.png")
plot_error_by_hour(test_predictions, chosen_model, figures_dir / "model_error_by_hour.png")
plot_model_comparison(validation_results, horizon_results, chosen_model, figures_dir / "model_comparison.png")

print("Model trained successfully. Model file, metrics and figures exported.")
