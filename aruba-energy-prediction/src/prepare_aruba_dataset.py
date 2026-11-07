
import pandas as pd
from pathlib import Path
import json


def load_data(file_path):
    return pd.read_json(file_path)

def check_duplicates(df):
    duplicate_ids = df["id"].duplicated().sum()

    if duplicate_ids > 0:
        raise ValueError(f"Found {duplicate_ids} duplicate record IDs.")

def inspect_duplicates(df):
    duplicate_rows = df[
        df.duplicated(
            subset=["station_id", "timestamp"],
            keep=False
        )
    ]

    measurement_columns = [
        "temperature_c",
        "humidity_pct",
        "wind_speed_kmh",
        "wind_direction_deg",
        "pressure_hpa",
        "precipitation_mm",
        "visibility_km",
        "uv_index"
    ]

    conflicting_groups = (
        duplicate_rows
        .groupby(["station_id", "timestamp"])[measurement_columns]
        .nunique()
        .gt(1)
        .any(axis=1)
        .sum()
    )

    if conflicting_groups > 0:
        raise ValueError(
            f"Found {conflicting_groups} conflicting duplicate groups."
        )

def remove_duplicates(df):
    return df.drop_duplicates(
        subset=["station_id", "timestamp"],
        keep="first"
    ).copy()

def validate_measurements(df):
    rules = {
        "temperature_c": (-90, 60),
        "humidity_pct": (0, 100),
        "wind_speed_kmh": (0, None),
        "wind_direction_deg": (0, 360),
        "pressure_hpa": (870, 1085),
        "precipitation_mm": (0, None),
        "visibility_km": (0, None),
        "uv_index": (0, None)
    }

    for column, (minimum, maximum) in rules.items():
        invalid = df[column].isna() | ~df[column].map(
            lambda value: pd.notna(value) and abs(value) != float("inf")
        )

        invalid = invalid | (df[column] < minimum)

        if maximum is not None:
            invalid = invalid | (df[column] > maximum)

        invalid_count = int(invalid.sum())

        if invalid_count > 0:
            raise ValueError(
                f"Found {invalid_count} invalid values in {column}."
            )

def check_time_gaps(df):
    sorted_df = df.sort_values(
        by=["station_id", "timestamp"]
    ).copy()

    sorted_df["time_difference"] = (
        sorted_df.groupby("station_id")["timestamp"]
        .diff()
    )

    expected_interval = pd.Timedelta(minutes=5)

    gaps = sorted_df[
        sorted_df["time_difference"] > expected_interval
    ].copy()

    gaps["previous_timestamp"] = (
        gaps["timestamp"] - gaps["time_difference"]
    )

    gaps["missing_readings"] = (
        gaps["time_difference"] / expected_interval - 1
    ).astype(int)

    return gaps

def validate_stations(readings, stations):
    if stations["id"].duplicated().any():
        raise ValueError("Duplicate station IDs found.")

    station_ids = set(stations["id"])
    reading_station_ids = set(readings["station_id"])

    unknown_stations = reading_station_ids - station_ids

    if unknown_stations:
        raise ValueError(
            f"Found {len(unknown_stations)} unknown station IDs."
        )

def merge_datasets(readings, stations):
    merged_df = pd.merge(
        readings,
        stations,
        left_on="station_id",
        right_on="id",
        how="left",
        suffixes=("_reading", "_station"),
        validate="many_to_one"
    )

    if len(merged_df) != len(readings):
        raise ValueError("Record count changed during merging.")

    if merged_df["name"].isna().any():
        raise ValueError("Some readings have no station metadata.")

    return merged_df

def organize_dataset(df):
    organized_df = df.copy()

    organized_df = organized_df.drop(
        columns=["id_station"]
    )

    organized_df = organized_df.rename(
        columns={
            "name": "station_name",
            "code": "station_code"
        }
    )

    organized_df = organized_df.sort_values(
        by=["timestamp", "station_id"]
    ).reset_index(drop=True)

    return organized_df

def export_dataset(df, output_path):
    output_path = Path(output_path)

    output_path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    df.to_csv(
        output_path,
        index=False
    )

def verify_export(file_path, expected_df):
    exported_df = pd.read_csv(
        file_path,
        parse_dates=["timestamp"]
    )

    if exported_df.shape != expected_df.shape:
        raise ValueError("Exported dataset dimensions do not match.")

    if exported_df.isna().any().any():
        raise ValueError("Exported dataset contains missing values.")

    if exported_df.duplicated(
        subset=["station_id", "timestamp"]
    ).any():
        raise ValueError("Exported dataset contains duplicate observations.")

    if not exported_df["timestamp"].is_monotonic_increasing:
        raise ValueError("Exported timestamps are not sorted.")

def generate_quality_report(original_df, cleaned_df, output_path):
    gaps = check_time_gaps(cleaned_df)

    report = {
        "original_records": len(original_df),
        "cleaned_records": len(cleaned_df),
        "duplicates_removed": len(original_df) - len(cleaned_df),
        "missing_values": int(cleaned_df.isnull().sum().sum()),
        "duplicate_observations_remaining": int(
            cleaned_df.duplicated(
                subset=["station_id", "timestamp"]
            ).sum()
        ),
        "number_of_stations": int(
            cleaned_df["station_id"].nunique()
        ),
        "time_series_gaps": len(gaps),
        "missing_time_series_observations": int(
            gaps["missing_readings"].sum()
        ),
        "first_timestamp": str(cleaned_df["timestamp"].min()),
        "last_timestamp": str(cleaned_df["timestamp"].max())
    }

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with open(output_path, "w", encoding="utf-8") as file:
        json.dump(report, file, indent=4)


project_root = Path(__file__).resolve().parent.parent

# Loading json files into usable format
readings_path = project_root / "data/raw/aruba_readings.json"
stations_path = project_root / "data/raw/aruba_stations.json"

readings = load_data(readings_path)
stations = load_data(stations_path)

# Check and remove any duplication in original files
check_duplicates(readings)
inspect_duplicates(readings)

cleaned_readings = remove_duplicates(readings)

check_duplicates(cleaned_readings)

# Validate numbers to be within reasonable range
validate_measurements(cleaned_readings)

# Check that stations are inside readings file and not duplicated
validate_stations(cleaned_readings, stations)

# Join readings with stations metadata
merged_dataset = merge_datasets(cleaned_readings, stations)
organized_readings = organize_dataset(merged_dataset)

# Export usable csv
output_path = (
    project_root / "data/processed/aruba_weather_cleaned.csv"
)

export_dataset(organized_readings, output_path)
verify_export(output_path, organized_readings)

# Quality report
report_path = (
    project_root / "data/processed/quality_report.json"
)

generate_quality_report(readings, organized_readings, report_path)

print("ETL completed successfully. Dataset and quality report exported.")
