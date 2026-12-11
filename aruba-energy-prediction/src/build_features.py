
import pandas as pd
import numpy as np
from pathlib import Path
import json


STEP = pd.Timedelta(minutes=5)

# Past farm output: the brief's minimum (5, 10, 15, 20 min) plus 30 and 60
LAG_MINUTES = [5, 10, 15, 20, 30, 60]

# Rolling windows over past output, ending at the current reading
ROLLING_MINUTES = [15, 30, 60]

# Trend: change in output over these periods
CHANGE_MINUTES = [5, 15]

# Targets: output this far in the future (RF-02). The model predicts t+15
HORIZON_MINUTES = [5, 10, 15, 20]
MAIN_HORIZON_MINUTES = 15

# The two stations whose wind drives the farm (same as build_wind_power.py)
FARM_STATIONS = ["WS-SNC-09", "WS-SAV-08"]

# The leakage check changes every input after this share of the timeline
# and confirms that no feature before that point changes
LEAKAGE_TEST_CUTOFF_SHARE = 0.5

TARGET_COLUMNS = [f"target_power_{minutes}min" for minutes in HORIZON_MINUTES]
MAIN_TARGET = f"target_power_{MAIN_HORIZON_MINUTES}min"


def load_wind_generation(file_path):
    if not file_path.exists():
        raise FileNotFoundError(
            f"{file_path} not found. "
            "Run build_wind_power.py first."
        )

    return pd.read_csv(file_path, parse_dates=["timestamp"])

def load_weather(file_path):
    if not file_path.exists():
        raise FileNotFoundError(
            f"{file_path} not found. "
            "Run prepare_aruba_dataset.py first."
        )

    return pd.read_csv(
        file_path,
        usecols=["timestamp", "station_code", "wind_speed_kmh", "wind_direction_deg"],
        parse_dates=["timestamp"]
    )

def load_time_table(file_path):
    if not file_path.exists():
        raise FileNotFoundError(
            f"{file_path} not found. "
            "Run build_data_model.py first."
        )

    return pd.read_csv(file_path, parse_dates=["timestamp"])

def summarise_weather(weather):
    # Island-wide wind: the median of the 12 stations is not moved by a
    # spike at a single station
    island_wind = weather.groupby("timestamp")["wind_speed_kmh"].median()

    # Wind direction at the farm: average of the two stations as vectors,
    # because angles cannot be averaged directly (359° and 1° are neighbours)
    farm = weather[weather["station_code"].isin(FARM_STATIONS)]
    radians = np.radians(farm["wind_direction_deg"])

    vectors = pd.DataFrame({
        "timestamp": farm["timestamp"],
        "sin": np.sin(radians),
        "cos": np.cos(radians)
    }).groupby("timestamp").mean()

    direction = np.degrees(np.arctan2(vectors["sin"], vectors["cos"])) % 360

    return pd.DataFrame({
        "island_wind_kmh": island_wind,
        "wind_direction_deg": direction
    })

def build_timeline(time_table, generation, weather_summary):
    # Put every input on the full five-minute timeline, including the
    # slots inside data gaps. Those slots stay empty, so any lag, window
    # or target that reaches into a gap becomes NaN and is dropped later,
    # instead of silently joining readings from either side of the gap
    if not time_table["timestamp"].is_monotonic_increasing:
        raise ValueError("Time table is not sorted.")

    if (time_table["timestamp"].diff().dropna() != STEP).any():
        raise ValueError("Time table is not a regular five-minute grid.")

    timeline = (
        time_table[["timestamp"]]
        .merge(
            generation[["timestamp", "power_kw", "hub_wind_ms", "air_density_kgm3"]],
            on="timestamp",
            how="left",
            validate="one_to_one"
        )
        .merge(
            weather_summary.reset_index(),
            on="timestamp",
            how="left",
            validate="one_to_one"
        )
    )

    if timeline["power_kw"].notna().sum() != len(generation):
        raise ValueError("Some generation rows do not match the time table.")

    return timeline.set_index("timestamp")

def past_window(series, minutes, statistic):
    # A window of the readings from (minutes - 5) ago up to now. It must
    # be complete: a window touching a gap gives NaN
    steps = minutes // 5

    return getattr(series.rolling(steps, min_periods=steps), statistic)()

def build_features(timeline):
    power = timeline["power_kw"]
    hub_wind = timeline["hub_wind_ms"]

    features = pd.DataFrame(index=timeline.index)

    # Current state
    features["power_kw"] = power
    features["hub_wind_ms"] = hub_wind
    features["air_density_kgm3"] = timeline["air_density_kgm3"]
    features["island_wind_kmh"] = timeline["island_wind_kmh"]

    # Past output (lag features)
    for minutes in LAG_MINUTES:
        features[f"power_lag_{minutes}min"] = power.shift(minutes // 5)

    # Rolling statistics of past output
    for minutes in ROLLING_MINUTES:
        for statistic in ["mean", "std", "min", "max"]:
            features[f"power_rolling_{statistic}_{minutes}min"] = past_window(
                power, minutes, statistic
            )

    # Trend
    for minutes in CHANGE_MINUTES:
        features[f"power_change_{minutes}min"] = power - power.shift(minutes // 5)

    features["hub_wind_lag_5min"] = hub_wind.shift(1)
    features["hub_wind_lag_15min"] = hub_wind.shift(3)
    features["hub_wind_change_15min"] = hub_wind - hub_wind.shift(3)
    features["island_wind_change_15min"] = (
        timeline["island_wind_kmh"] - timeline["island_wind_kmh"].shift(3)
    )

    # Direction as a point on a circle
    direction = np.radians(timeline["wind_direction_deg"])
    features["wind_direction_sin"] = np.sin(direction)
    features["wind_direction_cos"] = np.cos(direction)

    # Time of day as a point on a circle, so 23:55 and 00:00 are neighbours.
    # Hours are used as recorded (see docs/data_analysis.md)
    minutes_of_day = timeline.index.hour * 60 + timeline.index.minute
    angle = 2 * np.pi * minutes_of_day / (24 * 60)
    features["time_of_day_sin"] = np.sin(angle)
    features["time_of_day_cos"] = np.cos(angle)

    # Targets: output in the future
    for minutes in HORIZON_MINUTES:
        features[f"target_power_{minutes}min"] = power.shift(-(minutes // 5))

    features["target_timestamp"] = (
        features.index + pd.Timedelta(minutes=MAIN_HORIZON_MINUTES)
    )

    # RF-02: remove the rows made incomplete by the shifts (start and end
    # of the data, and around each gap)
    return features.dropna().reset_index()

def feature_columns(features):
    return [
        column for column in features.columns
        if column not in ["timestamp", "target_timestamp"] + TARGET_COLUMNS
    ]

def expected_row_count(timeline):
    # A row is complete when every reading from 60 minutes before to
    # 20 minutes after it exists
    has_reading = timeline["power_kw"].notna()
    steps_back = max(LAG_MINUTES + ROLLING_MINUTES) // 5
    steps_ahead = max(HORIZON_MINUTES) // 5

    window = steps_back + steps_ahead + 1
    complete = (
        has_reading.astype(int)
        .rolling(window, min_periods=window)
        .sum()
        .shift(-steps_ahead)
        == window
    )

    return int(complete.sum())

def validate_features(features, timeline):
    if features.isna().any().any():
        raise ValueError("Feature table contains missing values.")

    if not features["timestamp"].is_unique:
        raise ValueError("Feature table contains duplicate timestamps.")

    if not features["timestamp"].is_monotonic_increasing:
        raise ValueError("Feature table is not sorted.")

    expected = expected_row_count(timeline)

    if len(features) != expected:
        raise ValueError(f"Expected {expected} feature rows, found {len(features)}.")

    # Lags and targets must equal the output at exactly that time
    power = timeline["power_kw"]
    timestamps = features["timestamp"]

    for minutes in LAG_MINUTES:
        expected_values = power.reindex(timestamps - pd.Timedelta(minutes=minutes))

        if not np.array_equal(features[f"power_lag_{minutes}min"], expected_values):
            raise ValueError(f"power_lag_{minutes}min is not the output {minutes} min earlier.")

    for minutes in HORIZON_MINUTES:
        expected_values = power.reindex(timestamps + pd.Timedelta(minutes=minutes))

        if not np.array_equal(features[f"target_power_{minutes}min"], expected_values):
            raise ValueError(f"target_power_{minutes}min is not the output {minutes} min later.")

def validate_no_leakage(features, timeline):
    # Change every input value after a cutoff time and rebuild. If any
    # feature for a time before the cutoff changes, that feature was using
    # information from the future
    cutoff = timeline.index[int(len(timeline) * LEAKAGE_TEST_CUTOFF_SHARE)]

    altered = timeline.copy()
    future = altered.index >= cutoff
    numeric_columns = altered.select_dtypes("number").columns
    altered.loc[future, numeric_columns] = altered.loc[future, numeric_columns] * 1.5 + 7

    rebuilt = build_features(altered)
    inputs = feature_columns(features)

    before = features[features["timestamp"] < cutoff].set_index("timestamp")[inputs]
    after = rebuilt[rebuilt["timestamp"] < cutoff].set_index("timestamp")[inputs]

    if not before.equals(after):
        changed = [column for column in inputs if not before[column].equals(after[column])]
        raise ValueError(f"Features use future information: {changed}")

    # The opposite check: targets just before the cutoff point into the
    # altered future, so they must change. Otherwise the test above would
    # prove nothing
    timestamps = features["timestamp"]
    near_cutoff = (
        (timestamps >= cutoff - pd.Timedelta(minutes=max(HORIZON_MINUTES)))
        & (timestamps < cutoff)
    )

    original_targets = features[near_cutoff].set_index("timestamp")[TARGET_COLUMNS]
    rebuilt_targets = rebuilt.set_index("timestamp").loc[original_targets.index, TARGET_COLUMNS]

    if original_targets.empty or original_targets.equals(rebuilt_targets):
        raise ValueError("Leakage check is not sensitive: targets did not change.")

def export_features(features, output_path):
    output_path.parent.mkdir(parents=True, exist_ok=True)
    features.to_csv(output_path, index=False)

def verify_export(file_path, expected_df):
    exported = pd.read_csv(file_path, parse_dates=["timestamp", "target_timestamp"])

    if exported.shape != expected_df.shape:
        raise ValueError("Exported feature table dimensions do not match.")

    if exported.isna().any().any():
        raise ValueError("Exported feature table contains missing values.")

def generate_report(features, timeline, output_path):
    report = {
        "rows": len(features),
        "timeline_slots": len(timeline),
        "slots_with_output": int(timeline["power_kw"].notna().sum()),
        "rows_dropped_for_incomplete_history_or_target": int(
            timeline["power_kw"].notna().sum() - len(features)
        ),
        "first_timestamp": str(features["timestamp"].min()),
        "last_timestamp": str(features["timestamp"].max()),
        "main_target": MAIN_TARGET,
        "target_columns": TARGET_COLUMNS,
        "feature_columns": feature_columns(features),
        "number_of_features": len(feature_columns(features)),
        "leakage_check": "passed: no feature changes when future inputs change"
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)

    with open(output_path, "w", encoding="utf-8") as file:
        json.dump(report, file, indent=4)


project_root = Path(__file__).resolve().parent.parent

generation_path = project_root / "data/processed/wind/vader_piet_power.csv"
weather_path = project_root / "data/processed/aruba_weather_cleaned.csv"
time_path = project_root / "data/model/time.csv"
output_dir = project_root / "data/processed/wind"

# Load the outputs of build_wind_power.py, the weather ETL and the data model
wind_generation = load_wind_generation(generation_path)
weather_readings = load_weather(weather_path)
time_table = load_time_table(time_path)

# Put everything on the full five-minute timeline, gaps included
weather_summary = summarise_weather(weather_readings)
timeline = build_timeline(time_table, wind_generation, weather_summary)

# Build inputs and targets, then check them
feature_table = build_features(timeline)

validate_features(feature_table, timeline)
validate_no_leakage(feature_table, timeline)

# Export
output_path = output_dir / "wind_features.csv"
export_features(feature_table, output_path)
verify_export(output_path, feature_table)

generate_report(feature_table, timeline, output_dir / "features_report.json")

print("Features built successfully. Feature table and report exported.")
