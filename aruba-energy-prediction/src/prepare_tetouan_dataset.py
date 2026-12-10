
import pandas as pd
from pathlib import Path
import json


EXPECTED_INTERVAL = pd.Timedelta(minutes=10)

# The source does not state units: temperature and humidity are
# consistent with degrees C and %, the others are kept unit-free
COLUMN_NAMES = {
    "DateTime": "timestamp",
    "Temperature": "temperature_c",
    "Humidity": "humidity_pct",
    "Wind Speed": "wind_speed",
    "general diffuse flows": "general_diffuse_flows",
    "diffuse flows": "diffuse_flows",
    "Zone 1 Power Consumption": "zone1_power",
    "Zone 2  Power Consumption": "zone2_power",
    "Zone 3  Power Consumption": "zone3_power"
}

ZONE_COLUMNS = ["zone1_power", "zone2_power", "zone3_power"]

MEASUREMENT_COLUMNS = [
    "temperature_c",
    "humidity_pct",
    "wind_speed",
    "general_diffuse_flows",
    "diffuse_flows"
] + ZONE_COLUMNS


def load_data(file_path):
    return pd.read_csv(file_path)

def rename_columns(df):
    missing_columns = set(COLUMN_NAMES) - set(df.columns)

    if missing_columns:
        raise ValueError(f"Missing expected columns: {sorted(missing_columns)}")

    return df.rename(columns=COLUMN_NAMES)

def parse_timestamps(df):
    parsed_df = df.copy()

    parsed_df["timestamp"] = pd.to_datetime(
        parsed_df["timestamp"],
        format="%m/%d/%Y %H:%M"
    )

    return parsed_df

def check_duplicates(df):
    duplicate_timestamps = int(df["timestamp"].duplicated().sum())

    if duplicate_timestamps > 0:
        raise ValueError(f"Found {duplicate_timestamps} duplicate timestamps.")

def check_missing_values(df):
    missing_values = int(df.isna().sum().sum())

    if missing_values > 0:
        raise ValueError(f"Found {missing_values} missing values.")

def validate_measurements(df):
    rules = {
        "temperature_c": (-30, 60),
        "humidity_pct": (0, 100),
        "wind_speed": (0, None),
        "general_diffuse_flows": (0, None),
        "diffuse_flows": (0, None),
        "zone1_power": (0, None),
        "zone2_power": (0, None),
        "zone3_power": (0, None)
    }

    for column, (minimum, maximum) in rules.items():
        invalid = df[column] < minimum

        if maximum is not None:
            invalid = invalid | (df[column] > maximum)

        invalid_count = int(invalid.sum())

        if invalid_count > 0:
            raise ValueError(
                f"Found {invalid_count} invalid values in {column}."
            )

    if (df[ZONE_COLUMNS] == 0).any().any():
        raise ValueError("Found zero power consumption readings.")

def check_time_gaps(df):
    time_difference = df["timestamp"].diff()

    gaps = df[time_difference > EXPECTED_INTERVAL].copy()
    gaps["missing_readings"] = (
        time_difference[gaps.index] / EXPECTED_INTERVAL - 1
    ).astype(int)

    return gaps

def add_total_power(df):
    total_df = df.copy()
    total_df["total_power"] = total_df[ZONE_COLUMNS].sum(axis=1)

    return total_df

def export_dataset(df, output_path):
    output_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(output_path, index=False)

def verify_export(file_path, expected_df):
    exported_df = pd.read_csv(file_path, parse_dates=["timestamp"])

    if exported_df.shape != expected_df.shape:
        raise ValueError("Exported dataset dimensions do not match.")

    if exported_df.isna().any().any():
        raise ValueError("Exported dataset contains missing values.")

    if exported_df["timestamp"].duplicated().any():
        raise ValueError("Exported dataset contains duplicate timestamps.")

    if not exported_df["timestamp"].is_monotonic_increasing:
        raise ValueError("Exported timestamps are not sorted.")

def generate_quality_report(original_df, cleaned_df, output_path):
    gaps = check_time_gaps(cleaned_df)
    wind = cleaned_df["wind_speed"]

    report = {
        "original_records": len(original_df),
        "cleaned_records": len(cleaned_df),
        "records_removed": len(original_df) - len(cleaned_df),
        "missing_values": int(cleaned_df.isnull().sum().sum()),
        "duplicate_timestamps": int(
            cleaned_df["timestamp"].duplicated().sum()
        ),
        "time_series_gaps": len(gaps),
        "missing_time_series_observations": int(
            gaps["missing_readings"].sum()
        ),
        "first_timestamp": str(cleaned_df["timestamp"].min()),
        "last_timestamp": str(cleaned_df["timestamp"].max()),
        "total_power_min": round(float(cleaned_df["total_power"].min()), 2),
        "total_power_mean": round(float(cleaned_df["total_power"].mean()), 2),
        "total_power_max": round(float(cleaned_df["total_power"].max()), 2),
        "wind_speed_readings_below_1": int((wind < 1).sum()),
        "wind_speed_readings_1_to_4": int(((wind >= 1) & (wind < 4)).sum()),
        "wind_speed_readings_4_or_more": int((wind >= 4).sum())
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)

    with open(output_path, "w", encoding="utf-8") as file:
        json.dump(report, file, indent=4)


project_root = Path(__file__).resolve().parent.parent

raw_path = project_root / "data/raw/tetouan/tetouan_power_consumption.csv"
output_dir = project_root / "data/processed/tetouan"

# Load and standardise the raw file
raw_data = load_data(raw_path)
renamed_data = rename_columns(raw_data)
parsed_data = parse_timestamps(renamed_data)

# Validate
check_duplicates(parsed_data)
check_missing_values(parsed_data)
validate_measurements(parsed_data)

# Organise and add the prediction target (whole-city load)
sorted_data = parsed_data.sort_values(by="timestamp").reset_index(drop=True)
cleaned_data = add_total_power(sorted_data)

# Export usable csv
output_path = output_dir / "tetouan_clean.csv"

export_dataset(cleaned_data, output_path)
verify_export(output_path, cleaned_data)

# Quality report
generate_quality_report(
    raw_data,
    cleaned_data,
    output_dir / "tetouan_quality_report.json"
)

print("Tetouan ETL completed successfully. Dataset and quality report exported.")
