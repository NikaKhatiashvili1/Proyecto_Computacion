
import pandas as pd
from pathlib import Path
import json
import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.colors import LinearSegmentedColormap


READINGS_PER_DAY = 288

MEASUREMENT_COLUMNS = [
    "temperature_c",
    "humidity_pct",
    "wind_speed_kmh",
    "wind_direction_deg",
    "pressure_hpa",
    "precipitation_mm",
    "visibility_km",
    "uv_index"
]

# Wind direction is an angle (359 and 1 degrees are neighbours),
# so a linear correlation would be misleading for it
CORRELATION_COLUMNS = [
    column for column in MEASUREMENT_COLUMNS
    if column != "wind_direction_deg"
]

LABELS = {
    "temperature_c": "Temperature (°C)",
    "humidity_pct": "Humidity (%)",
    "wind_speed_kmh": "Wind speed (km/h)",
    "wind_direction_deg": "Wind direction (°)",
    "pressure_hpa": "Pressure (hPa)",
    "precipitation_mm": "Precipitation (mm)",
    "visibility_km": "Visibility (km)",
    "uv_index": "UV index"
}

# Chart colours
SERIES_COLOR = "#257de0"
SERIES_LIGHT_COLOR = "#9dc8f7"
PRIMARY_INK = "#191919"
SECONDARY_INK = "#666666"
GRID_COLOR = "#e7e7e7"
AXIS_COLOR = "#c2c2c2"
GAP_SHADE_COLOR = "#efefef"

CORRELATION_COLORMAP = LinearSegmentedColormap.from_list(
    "blue_gray_red",
    ["#1757ac", "#efefef", "#ec4647"]
)


def load_cleaned_dataset(file_path):
    if not file_path.exists():
        raise FileNotFoundError(
            f"{file_path} not found. "
            "Run prepare_aruba_dataset.py first."
        )

    return pd.read_csv(file_path, parse_dates=["timestamp"])

def load_gaps(file_path):
    if not file_path.exists():
        raise FileNotFoundError(
            f"{file_path} not found. "
            "Run build_data_model.py first."
        )

    return pd.read_csv(file_path, parse_dates=["gap_start", "gap_end"])

def validate_input(df, quality_report):
    if len(df) != quality_report["cleaned_records"]:
        raise ValueError(
            "Cleaned dataset row count does not match the quality report."
        )

    if df[MEASUREMENT_COLUMNS].isna().any().any():
        raise ValueError("Cleaned dataset contains missing measurements.")

def choose_font():
    installed_fonts = {font.name for font in font_manager.fontManager.ttflist}

    for font in ["Segoe UI", "Helvetica", "Arial"]:
        if font in installed_fonts:
            return font

    # Bundled with matplotlib, always available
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

def export_table(df, output_path, index=True):
    output_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(output_path, index=index)

def build_summary_statistics(df):
    summary = df[MEASUREMENT_COLUMNS].describe().T.round(2)
    summary.index.name = "variable"

    return summary

def build_station_summary(df):
    station_summary = (
        df.groupby(["station_name", "station_code", "district", "elevation_m"])
        .agg(
            readings=("id_reading", "count"),
            mean_temperature_c=("temperature_c", "mean"),
            mean_humidity_pct=("humidity_pct", "mean"),
            mean_wind_speed_kmh=("wind_speed_kmh", "mean"),
            mean_pressure_hpa=("pressure_hpa", "mean"),
            total_precipitation_mm=("precipitation_mm", "sum"),
            mean_visibility_km=("visibility_km", "mean"),
            mean_uv_index=("uv_index", "mean")
        )
        .round(2)
        .sort_values(by="mean_temperature_c", ascending=False)
        .reset_index()
    )

    return station_summary

def build_monthly_summary(df):
    number_of_stations = df["station_id"].nunique()
    month = df["timestamp"].dt.tz_localize(None).dt.to_period("M")

    monthly = (
        df.assign(month=month, date=df["timestamp"].dt.date)
        .groupby("month")
        .agg(
            readings=("id_reading", "count"),
            days_with_data=("date", "nunique"),
            mean_temperature_c=("temperature_c", "mean"),
            mean_precipitation_per_reading=("precipitation_mm", "mean")
        )
    )

    expected_readings = (
        monthly.index.days_in_month * READINGS_PER_DAY * number_of_stations
    )

    monthly["coverage_pct"] = monthly["readings"] / expected_readings * 100

    # Rainfall as a daily rate, so months with missing days stay comparable
    monthly["avg_daily_rainfall_mm"] = (
        monthly["mean_precipitation_per_reading"] * READINGS_PER_DAY
    )

    monthly["is_partial_month"] = monthly["coverage_pct"] < 99

    monthly = monthly.drop(columns=["mean_precipitation_per_reading"])
    monthly.index = monthly.index.astype(str)

    return monthly.round(2)

def build_correlation_matrix(df):
    return df[CORRELATION_COLUMNS].corr().round(2)

def plot_daily_cycle(df, output_path):
    # Hours are used exactly as recorded: the UV cycle suggests the
    # timestamps are local time despite their UTC label, so no
    # timezone conversion is applied
    recorded_hour = df["timestamp"].dt.hour
    hourly = df.groupby(recorded_hour)[
        ["temperature_c", "humidity_pct", "wind_speed_kmh", "uv_index"]
    ].mean()

    fig, axes = plt.subplots(2, 2, figsize=(10, 6.5), sharex=True)

    for ax, column in zip(axes.flat, hourly.columns):
        ax.plot(hourly.index, hourly[column], color=SERIES_COLOR, linewidth=2)

        peak_hour = hourly[column].idxmax()
        peak_value = hourly[column].max()
        ax.plot(peak_hour, peak_value, "o", color=SERIES_COLOR, markersize=6)
        ax.annotate(
            f"peak {peak_value:.1f} at {peak_hour:02d}:00",
            (peak_hour, peak_value),
            textcoords="offset points",
            xytext=(0, 8),
            ha="center",
            fontsize=9,
            color=PRIMARY_INK
        )

        ax.set_title(LABELS[column], loc="left")
        ax.set_xticks(range(0, 24, 3))
        ax.set_xticklabels([f"{hour:02d}:00" for hour in range(0, 24, 3)])
        ax.margins(y=0.2)

    for ax in axes[1]:
        ax.set_xlabel("Hour of day, as recorded in the timestamps")

    fig.suptitle(
        "Average daily cycle, all stations",
        x=0.01, ha="left", fontsize=13, fontweight="bold"
    )
    fig.tight_layout()

    save_figure(fig, output_path)

def plot_correlation_heatmap(correlation, output_path):
    labels = [LABELS[column] for column in correlation.columns]

    fig, ax = plt.subplots(figsize=(8, 6.5))
    image = ax.imshow(correlation, cmap=CORRELATION_COLORMAP, vmin=-1, vmax=1)

    for row in range(len(correlation)):
        for column in range(len(correlation)):
            value = correlation.iloc[row, column]
            text_color = "white" if abs(value) >= 0.6 else PRIMARY_INK
            ax.text(
                column, row, f"{value:.2f}",
                ha="center", va="center", fontsize=9, color=text_color
            )

    ax.set_xticks(range(len(labels)))
    ax.set_xticklabels(labels, rotation=35, ha="right")
    ax.set_yticks(range(len(labels)))
    ax.set_yticklabels(labels)
    ax.grid(False)

    for spine in ax.spines.values():
        spine.set_visible(False)

    colorbar = fig.colorbar(image, ax=ax, shrink=0.8)
    colorbar.set_label("Pearson correlation")
    colorbar.outline.set_visible(False)

    ax.set_title(
        "Correlation between weather variables\n"
        "(wind direction excluded: it is an angle)",
        loc="left"
    )
    fig.tight_layout()

    save_figure(fig, output_path)

def plot_station_comparison(station_summary, output_path):
    ordered = station_summary.sort_values(by="mean_temperature_c")
    labels = [
        f"{row.station_name} ({row.district}, {row.elevation_m} m)"
        for row in ordered.itertuples()
    ]
    positions = range(len(ordered))

    fig, axes = plt.subplots(1, 2, figsize=(11, 5.5), sharey=True)

    panels = [
        ("mean_temperature_c", "Mean temperature (°C)"),
        ("mean_wind_speed_kmh", "Mean wind speed (km/h)")
    ]

    for ax, (column, title) in zip(axes, panels):
        ax.hlines(
            positions, ordered[column].min(), ordered[column],
            color=GRID_COLOR, linewidth=1
        )
        ax.plot(
            ordered[column], positions, "o",
            color=SERIES_COLOR, markersize=8,
            markeredgecolor="white", markeredgewidth=2
        )
        ax.set_title(title, loc="left")
        ax.grid(axis="y", visible=False)
        ax.margins(x=0.15)

    axes[0].set_yticks(list(positions))
    axes[0].set_yticklabels(labels)

    fig.suptitle(
        "Station comparison (stations ordered by mean temperature)",
        x=0.01, ha="left", fontsize=13, fontweight="bold"
    )
    fig.tight_layout()

    save_figure(fig, output_path)

def plot_data_coverage(df, gaps, output_path):
    number_of_stations = df["station_id"].nunique()
    expected_per_day = number_of_stations * READINGS_PER_DAY

    daily_counts = df.groupby(df["timestamp"].dt.floor("D")).size()
    all_days = pd.date_range(
        daily_counts.index.min(), daily_counts.index.max(), freq="D"
    )
    daily_counts = daily_counts.reindex(all_days, fill_value=0)

    gap_periods = (
        gaps.groupby(["gap_start", "gap_end"])
        .size()
        .reset_index()
    )

    fig, ax = plt.subplots(figsize=(11, 4))

    for period in gap_periods.itertuples():
        ax.axvspan(
            period.gap_start, period.gap_end,
            color=GAP_SHADE_COLOR, zorder=0
        )
        ax.annotate(
            f"gap\n{period.gap_start.day} {period.gap_start:%b} – "
            f"{period.gap_end.day} {period.gap_end:%b}",
            (period.gap_end, expected_per_day * 0.45),
            textcoords="offset points",
            xytext=(8, 0),
            fontsize=8,
            color=SECONDARY_INK
        )

    ax.axhline(expected_per_day, color=AXIS_COLOR, linewidth=1)
    ax.annotate(
        f"expected: {expected_per_day:,} per day "
        f"({number_of_stations} stations × {READINGS_PER_DAY})",
        (daily_counts.index.min(), expected_per_day),
        textcoords="offset points",
        xytext=(0, 6),
        fontsize=8,
        color=SECONDARY_INK
    )

    ax.plot(
        daily_counts.index, daily_counts.values,
        color=SERIES_COLOR, linewidth=2
    )

    ax.set_ylim(0, expected_per_day * 1.15)
    ax.set_ylabel("Readings per day")
    ax.set_xlabel("Date, as recorded in the timestamps")
    ax.set_title(
        "Data coverage: readings per day, all stations",
        loc="left", fontsize=13, fontweight="bold"
    )
    fig.tight_layout()

    save_figure(fig, output_path)

def plot_monthly_rainfall(monthly_summary, output_path):
    colors = [
        SERIES_LIGHT_COLOR if partial else SERIES_COLOR
        for partial in monthly_summary["is_partial_month"]
    ]
    month_labels = [
        pd.Period(month).strftime("%b\n%Y")
        for month in monthly_summary.index
    ]

    fig, ax = plt.subplots(figsize=(11, 4.5))

    ax.bar(
        month_labels,
        monthly_summary["avg_daily_rainfall_mm"],
        color=colors,
        width=0.75,
        edgecolor="white",
        linewidth=2
    )

    ax.grid(axis="x", visible=False)
    ax.set_ylabel("Average rainfall per station (mm/day)")
    ax.set_title(
        "Average daily rainfall by month",
        loc="left", fontsize=13, fontweight="bold"
    )

    legend_handles = [
        plt.Rectangle((0, 0), 1, 1, color=SERIES_COLOR),
        plt.Rectangle((0, 0), 1, 1, color=SERIES_LIGHT_COLOR)
    ]
    ax.legend(
        legend_handles,
        ["Complete month", "Partial month (data gap or end of data)"],
        frameon=False,
        loc="upper right"
    )
    fig.tight_layout()

    save_figure(fig, output_path)


project_root = Path(__file__).resolve().parent.parent

cleaned_path = project_root / "data/processed/aruba_weather_cleaned.csv"
report_path = project_root / "data/processed/quality_report.json"
gaps_path = project_root / "data/model/data_gaps.csv"
figures_dir = project_root / "reports/figures"
tables_dir = project_root / "reports/tables"

# Load inputs
cleaned_dataset = load_cleaned_dataset(cleaned_path)
gaps = load_gaps(gaps_path)

with open(report_path, encoding="utf-8") as file:
    quality_report = json.load(file)

validate_input(cleaned_dataset, quality_report)

# Summary tables
summary_statistics = build_summary_statistics(cleaned_dataset)
station_summary = build_station_summary(cleaned_dataset)
monthly_summary = build_monthly_summary(cleaned_dataset)
correlation_matrix = build_correlation_matrix(cleaned_dataset)

export_table(summary_statistics, tables_dir / "summary_statistics.csv")
export_table(station_summary, tables_dir / "station_summary.csv", index=False)
export_table(monthly_summary, tables_dir / "monthly_summary.csv")
export_table(correlation_matrix, tables_dir / "correlation_matrix.csv")

# Figures
apply_chart_style()

plot_daily_cycle(cleaned_dataset, figures_dir / "daily_cycle.png")
plot_correlation_heatmap(
    correlation_matrix, figures_dir / "correlation_heatmap.png"
)
plot_station_comparison(station_summary, figures_dir / "station_comparison.png")
plot_data_coverage(cleaned_dataset, gaps, figures_dir / "data_coverage.png")
plot_monthly_rainfall(monthly_summary, figures_dir / "monthly_rainfall.png")

print("Analysis completed successfully. Figures and tables exported.")
