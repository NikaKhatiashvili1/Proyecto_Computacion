
import pandas as pd
from pathlib import Path
from datetime import timedelta, timezone
import json


EXPECTED_INTERVAL = pd.Timedelta(minutes=5)

# Aruba uses UTC-4 all year (no daylight saving time)
ARUBA_TIMEZONE = timezone(timedelta(hours=-4))

STATION_COLUMNS = [
    "station_id",
    "station_name",
    "station_code",
    "latitude",
    "longitude",
    "elevation_m",
    "district",
    "is_active"
]

READING_COLUMNS = [
    "id_reading",
    "station_id",
    "timestamp",
    "temperature_c",
    "humidity_pct",
    "wind_speed_kmh",
    "wind_direction_deg",
    "pressure_hpa",
    "precipitation_mm",
    "visibility_km",
    "uv_index"
]


def load_cleaned_dataset(file_path):
    if not file_path.exists():
        raise FileNotFoundError(
            f"{file_path} not found. "
            "Run prepare_aruba_dataset.py first."
        )

    return pd.read_csv(file_path, parse_dates=["timestamp"])

def build_stations_table(df):
    return (
        df[STATION_COLUMNS]
        .drop_duplicates()
        .sort_values(by="station_code")
        .reset_index(drop=True)
    )

def build_readings_table(df):
    return df[READING_COLUMNS].copy()

def build_time_table(readings):
    timestamps = pd.date_range(
        start=readings["timestamp"].min(),
        end=readings["timestamp"].max(),
        freq=EXPECTED_INTERVAL
    )

    local_timestamps = timestamps.tz_convert(ARUBA_TIMEZONE)

    stations_reporting = (
        readings.groupby("timestamp")["station_id"]
        .nunique()
        .reindex(timestamps, fill_value=0)
        .to_numpy()
    )

    time_table = pd.DataFrame({
        "timestamp_utc": timestamps,
        "timestamp_local": local_timestamps,
        "date_local": local_timestamps.date,
        "year": local_timestamps.year,
        "month": local_timestamps.month,
        "day": local_timestamps.day,
        "hour_local": local_timestamps.hour,
        "minute": local_timestamps.minute,
        "day_of_week": local_timestamps.day_of_week,
        "day_name": local_timestamps.day_name(),
        "is_weekend": local_timestamps.day_of_week >= 5,
        "stations_reporting": stations_reporting,
    })

    time_table["has_readings"] = time_table["stations_reporting"] > 0

    return time_table

def build_gaps_table(readings):
    sorted_df = readings.sort_values(
        by=["station_id", "timestamp"]
    ).copy()

    sorted_df["time_difference"] = (
        sorted_df.groupby("station_id")["timestamp"]
        .diff()
    )

    gaps = sorted_df[
        sorted_df["time_difference"] > EXPECTED_INTERVAL
    ].copy()

    gaps["gap_start"] = (
        gaps["timestamp"] - gaps["time_difference"] + EXPECTED_INTERVAL
    )

    gaps["gap_end"] = gaps["timestamp"] - EXPECTED_INTERVAL

    gaps["missing_readings"] = (
        gaps["time_difference"] / EXPECTED_INTERVAL - 1
    ).astype(int)

    gaps = gaps.sort_values(
        by=["gap_start", "station_id"]
    ).reset_index(drop=True)

    gaps.insert(0, "gap_id", range(1, len(gaps) + 1))

    return gaps[
        ["gap_id", "station_id", "gap_start", "gap_end", "missing_readings"]
    ]

def export_table(df, output_path):
    output_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(output_path, index=False)

def load_model_tables(model_dir):
    stations = pd.read_csv(model_dir / "stations.csv")

    readings = pd.read_csv(
        model_dir / "readings.csv",
        parse_dates=["timestamp"]
    )

    time_table = pd.read_csv(
        model_dir / "time.csv",
        parse_dates=["timestamp_utc"]
    )

    gaps = pd.read_csv(
        model_dir / "data_gaps.csv",
        parse_dates=["gap_start", "gap_end"]
    )

    return stations, readings, time_table, gaps

def check_primary_key(df, column, table_name):
    if df[column].isna().any():
        raise ValueError(f"{table_name}.{column} contains missing keys.")

    if df[column].duplicated().any():
        raise ValueError(f"{table_name}.{column} contains duplicate keys.")

def check_foreign_key(child, child_column, parent, parent_column, name):
    unmatched = ~child[child_column].isin(parent[parent_column])

    if unmatched.any():
        raise ValueError(
            f"{name}: {int(unmatched.sum())} rows in {child_column} "
            f"have no match in {parent_column}."
        )

def validate_keys(stations, readings, time_table, gaps):
    check_primary_key(stations, "station_id", "stations")
    check_primary_key(readings, "id_reading", "readings")
    check_primary_key(time_table, "timestamp_utc", "time")
    check_primary_key(gaps, "gap_id", "data_gaps")

    if readings.duplicated(subset=["station_id", "timestamp"]).any():
        raise ValueError("readings contains duplicate station/timestamp pairs.")

    check_foreign_key(
        readings, "station_id", stations, "station_id",
        "readings -> stations"
    )
    check_foreign_key(
        readings, "timestamp", time_table, "timestamp_utc",
        "readings -> time"
    )
    check_foreign_key(
        gaps, "station_id", stations, "station_id",
        "data_gaps -> stations"
    )
    check_foreign_key(
        gaps, "gap_start", time_table, "timestamp_utc",
        "data_gaps.gap_start -> time"
    )
    check_foreign_key(
        gaps, "gap_end", time_table, "timestamp_utc",
        "data_gaps.gap_end -> time"
    )

def validate_coverage(readings, time_table, gaps, quality_report):
    if len(gaps) != quality_report["time_series_gaps"]:
        raise ValueError("Gap count does not match the quality report.")

    if gaps["missing_readings"].sum() != quality_report[
        "missing_time_series_observations"
    ]:
        raise ValueError(
            "Missing reading count does not match the quality report."
        )

    number_of_stations = readings["station_id"].nunique()
    expected_slots = len(time_table) * number_of_stations
    accounted_slots = len(readings) + gaps["missing_readings"].sum()

    if accounted_slots != expected_slots:
        raise ValueError(
            "Readings and gaps do not account for every station time slot."
        )

    gap_timestamps = set()

    for gap in gaps.itertuples():
        gap_timestamps.update(
            pd.date_range(gap.gap_start, gap.gap_end, freq=EXPECTED_INTERVAL)
        )

    empty_slots = set(
        time_table.loc[~time_table["has_readings"], "timestamp_utc"]
    )

    if empty_slots != gap_timestamps:
        raise ValueError(
            "Time slots without readings do not match the recorded gaps."
        )

def validate_rebuild(stations, readings, cleaned_df):
    rebuilt = pd.merge(
        readings,
        stations,
        on="station_id",
        how="left",
        validate="many_to_one"
    )

    rebuilt = rebuilt[cleaned_df.columns]

    if not rebuilt.equals(cleaned_df):
        raise ValueError(
            "Joining readings and stations does not reproduce "
            "the cleaned dataset."
        )


project_root = Path(__file__).resolve().parent.parent

cleaned_path = project_root / "data/processed/aruba_weather_cleaned.csv"
report_path = project_root / "data/processed/quality_report.json"
model_dir = project_root / "data/model"

# Load the output of prepare_aruba_dataset.py
cleaned_dataset = load_cleaned_dataset(cleaned_path)

with open(report_path, encoding="utf-8") as file:
    quality_report = json.load(file)

# Split the cleaned dataset into related tables
stations_table = build_stations_table(cleaned_dataset)
readings_table = build_readings_table(cleaned_dataset)
time_table = build_time_table(readings_table)
gaps_table = build_gaps_table(readings_table)

# Export tables
export_table(stations_table, model_dir / "stations.csv")
export_table(readings_table, model_dir / "readings.csv")
export_table(time_table, model_dir / "time.csv")
export_table(gaps_table, model_dir / "data_gaps.csv")

# Validate the exported files, not the in-memory tables
stations, readings, time_table, gaps = load_model_tables(model_dir)

validate_keys(stations, readings, time_table, gaps)
validate_coverage(readings, time_table, gaps, quality_report)
validate_rebuild(stations, readings, cleaned_dataset)

print("Data model built successfully. Related tables exported and validated.")
