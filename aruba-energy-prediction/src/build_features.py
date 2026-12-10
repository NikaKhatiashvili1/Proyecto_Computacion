
import pandas as pd
from pathlib import Path


STEP = pd.Timedelta(minutes=10)

# Forecast 20 minutes ahead (2 steps of 10 minutes)
HORIZON_STEPS = 2

STEPS_PER_DAY = 144

# Past load at 10, 20, 30 and 60 minutes before the forecast moment
LAG_STEPS = [1, 2, 3, 6]

# One hour of history for rolling statistics
ROLLING_STEPS = 6

WEATHER_COLUMNS = ["temperature_c", "humidity_pct", "wind_speed"]

TARGET_COLUMN = "target_total_power_20min"


def load_clean_dataset(file_path):
    if not file_path.exists():
        raise FileNotFoundError(
            f"{file_path} not found. "
            "Run prepare_tetouan_dataset.py first."
        )

    return pd.read_csv(file_path, parse_dates=["timestamp"])

def check_regular_timeline(df):
    # Shifting rows by position is only correct when every step is
    # exactly 10 minutes, so stop if the timeline has any gap
    if not df["timestamp"].is_monotonic_increasing:
        raise ValueError("Timestamps are not sorted.")

    irregular_steps = int((df["timestamp"].diff().dropna() != STEP).sum())

    if irregular_steps > 0:
        raise ValueError(
            f"Found {irregular_steps} irregular time steps. "
            "Lag features would cross gaps."
        )

def build_features(df):
    power = df["total_power"]
    target_timestamp = df["timestamp"] + HORIZON_STEPS * STEP

    features = pd.DataFrame({
        "timestamp": df["timestamp"],
        "target_timestamp": target_timestamp,
        "total_power": power
    })

    for steps in LAG_STEPS:
        features[f"total_power_lag_{steps * 10}min"] = power.shift(steps)

    features["total_power_rolling_mean_1h"] = (
        power.rolling(ROLLING_STEPS).mean()
    )
    features["total_power_rolling_std_1h"] = (
        power.rolling(ROLLING_STEPS).std()
    )

    # Load at the target time one day earlier, already known when forecasting
    features["total_power_target_time_yesterday"] = power.shift(
        STEPS_PER_DAY - HORIZON_STEPS
    )

    for column in WEATHER_COLUMNS:
        features[column] = df[column]

    # The calendar of the target time is known in advance
    features["target_hour"] = target_timestamp.dt.hour
    features["target_day_of_week"] = target_timestamp.dt.day_of_week
    features["target_is_weekend"] = target_timestamp.dt.day_of_week >= 5

    features[TARGET_COLUMN] = power.shift(-HORIZON_STEPS)

    # Drop rows with incomplete history (about the first day) and the
    # last rows, whose target lies beyond the end of the data
    return features.dropna().reset_index(drop=True)

def validate_no_leakage(features, clean_df):
    power_by_time = clean_df.set_index("timestamp")["total_power"]

    lag_columns = {
        f"total_power_lag_{steps * 10}min": steps for steps in LAG_STEPS
    }
    lag_columns["total_power"] = 0
    lag_columns["total_power_target_time_yesterday"] = (
        STEPS_PER_DAY - HORIZON_STEPS
    )

    for column, steps in lag_columns.items():
        expected = power_by_time.reindex(
            features["timestamp"] - steps * STEP
        ).to_numpy()

        if not (features[column].to_numpy() == expected).all():
            raise ValueError(
                f"{column} does not match the load {steps} steps earlier."
            )

    expected_target = power_by_time.reindex(
        features["timestamp"] + HORIZON_STEPS * STEP
    ).to_numpy()

    if not (features[TARGET_COLUMN].to_numpy() == expected_target).all():
        raise ValueError("Target does not match the load 20 minutes ahead.")

    if not (
        features["target_timestamp"] - features["timestamp"]
        == HORIZON_STEPS * STEP
    ).all():
        raise ValueError("Target timestamps are not 20 minutes ahead.")

def validate_features(features, clean_df):
    if features.isna().any().any():
        raise ValueError("Feature table contains missing values.")

    # Rows lost at the start: the longest lag (target time yesterday).
    # Rows lost at the end: no target exists yet.
    longest_lag = STEPS_PER_DAY - HORIZON_STEPS
    expected_rows = len(clean_df) - longest_lag - HORIZON_STEPS

    if len(features) != expected_rows:
        raise ValueError(
            f"Expected {expected_rows} feature rows, found {len(features)}."
        )

def export_features(df, output_path):
    output_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(output_path, index=False)


project_root = Path(__file__).resolve().parent.parent

clean_path = project_root / "data/processed/tetouan/tetouan_clean.csv"
features_path = project_root / "data/processed/tetouan/tetouan_features.csv"

# Load the output of prepare_tetouan_dataset.py
clean_dataset = load_clean_dataset(clean_path)
check_regular_timeline(clean_dataset)

# Build features and the 20-minute-ahead target
feature_table = build_features(clean_dataset)

validate_features(feature_table, clean_dataset)
validate_no_leakage(feature_table, clean_dataset)

export_features(feature_table, features_path)

print("Features built successfully. Feature table exported.")
