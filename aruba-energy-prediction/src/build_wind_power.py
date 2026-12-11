
import pandas as pd
import numpy as np
from pathlib import Path
import json
import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
from matplotlib import font_manager


# Vader Piet wind farm (sources: data/raw/wind/SOURCE.md). Checked at
# run time against the data scraped by scrape_wind_sources.py
NUMBER_OF_TURBINES = 10
TURBINE_RATED_KW = 3000
FARM_CAPACITY_KW = NUMBER_OF_TURBINES * TURBINE_RATED_KW
HUB_HEIGHT_M = 80

# Assumed: the source does not state the anemometer height, so the
# meteorological standard of 10 m is used
MEASUREMENT_HEIGHT_M = 10

# The two coastal stations closest to the farm (about 4.5 and 7 km)
FARM_STATIONS = ["WS-SNC-09", "WS-SAV-08"]

# Wake, availability and electrical losses: a stated assumption
FARM_LOSSES = 0.10

# Published yearly output: 109 GWh measured (2010-2011) and 126.1 GWh
# expected. The wind shear exponent is calibrated to the midpoint
PUBLISHED_ANNUAL_GWH_LOW = 109.0
PUBLISHED_ANNUAL_GWH_HIGH = 126.1
TARGET_ANNUAL_GWH = (PUBLISHED_ANNUAL_GWH_LOW + PUBLISHED_ANNUAL_GWH_HIGH) / 2

# Physically plausible range for the wind shear exponent
SHEAR_SEARCH_RANGE = (0.05, 0.35)
SHEAR_PLAUSIBLE_RANGE = (0.10, 0.30)
TEXTBOOK_SHEAR_EXPONENT = 0.14

STANDARD_AIR_DENSITY = 1.225
DRY_AIR_GAS_CONSTANT = 287.05
HOURS_PER_YEAR = 8760

# A station reading is a spike when it differs from the island median
# (after removing the station's usual offset) by more than this many
# robust standard deviations
SPIKE_THRESHOLD = 6

# Thresholds from the brief (RF-03 and RF-06), checked against the data
BRIEF_THRESHOLDS_KW = {
    "dispatch_rule_500kw": 500,
    "critical_15pct": 0.15 * FARM_CAPACITY_KW,
    "moderate_40pct": 0.40 * FARM_CAPACITY_KW
}

# Chart colours (same palette as analyze_dataset.py)
SERIES_COLOR = "#257de0"
SERIES_LIGHT_COLOR = "#9dc8f7"
PRIMARY_INK = "#191919"
SECONDARY_INK = "#666666"
GRID_COLOR = "#e7e7e7"
AXIS_COLOR = "#c2c2c2"
GAP_SHADE_COLOR = "#efefef"
ALERT_COLOR = "#ec4647"
WARNING_COLOR = "#e6a23c"


def load_cleaned_dataset(file_path):
    if not file_path.exists():
        raise FileNotFoundError(
            f"{file_path} not found. "
            "Run prepare_aruba_dataset.py first."
        )

    return pd.read_csv(
        file_path,
        usecols=[
            "timestamp",
            "station_code",
            "wind_speed_kmh",
            "temperature_c",
            "pressure_hpa"
        ],
        parse_dates=["timestamp"]
    )

def load_power_curve(file_path):
    if not file_path.exists():
        raise FileNotFoundError(f"{file_path} not found.")

    curve = pd.read_csv(file_path)

    if not curve["wind_speed_ms"].is_monotonic_increasing:
        raise ValueError("Power curve wind speeds are not increasing.")

    if curve["power_kw"].max() != TURBINE_RATED_KW:
        raise ValueError("Power curve maximum does not match the rated power.")

    if (curve["power_kw"] < 0).any():
        raise ValueError("Power curve contains negative power.")

    return curve

def check_against_scraped_sources(file_path):
    # The farm constants above must match the scraped source data
    if not file_path.exists():
        raise FileNotFoundError(
            f"{file_path} not found. "
            "Run scrape_wind_sources.py first."
        )

    with open(file_path, encoding="utf-8") as file:
        farm = json.load(file)["farm"]

    expected = {
        "number_of_turbines": NUMBER_OF_TURBINES,
        "turbine_rated_mw": TURBINE_RATED_KW / 1000,
        "hub_height_m": HUB_HEIGHT_M
    }

    for key, value in expected.items():
        if farm[key] != value:
            raise ValueError(
                f"Scraped {key} is {farm[key]}, but this script uses {value}."
            )

def load_time_table(file_path):
    if not file_path.exists():
        raise FileNotFoundError(
            f"{file_path} not found. "
            "Run build_data_model.py first."
        )

    return pd.read_csv(file_path, parse_dates=["timestamp"])

def check_farm_stations(df):
    missing = set(FARM_STATIONS) - set(df["station_code"])

    if missing:
        raise ValueError(f"Farm stations missing from the data: {sorted(missing)}")

def find_wind_spikes(df):
    wind = df.pivot(
        index="timestamp",
        columns="station_code",
        values="wind_speed_kmh"
    )

    island_median = wind.median(axis=1)

    # Elevated stations are always windier, so each station's usual
    # offset from the island median is removed before comparing
    difference = wind.sub(island_median, axis=0)
    station_offset = difference.median()
    residual = difference - station_offset

    robust_std = residual.abs().median() * 1.4826
    is_spike = residual.abs() > SPIKE_THRESHOLD * robust_std

    # Replacement uses only readings from the same timestamp, so no
    # future information enters the cleaned series
    expected_wind = pd.DataFrame(
        {station: island_median + station_offset[station] for station in wind.columns}
    )

    cleaned_wind = wind.mask(is_spike, expected_wind)

    return cleaned_wind, is_spike

def build_farm_weather(df, cleaned_wind, is_spike):
    farm_rows = df[df["station_code"].isin(FARM_STATIONS)]

    weather = farm_rows.groupby("timestamp")[
        ["temperature_c", "pressure_hpa"]
    ].mean()

    stations_reporting = farm_rows.groupby("timestamp")["station_code"].nunique()

    if (stations_reporting != len(FARM_STATIONS)).any():
        raise ValueError("Some timestamps lack a reading from a farm station.")

    weather["station_wind_kmh"] = cleaned_wind[FARM_STATIONS].mean(axis=1)
    weather["wind_spike_replaced"] = is_spike[FARM_STATIONS].any(axis=1)

    return weather

def calculate_air_density(weather):
    temperature_k = weather["temperature_c"] + 273.15
    pressure_pa = weather["pressure_hpa"] * 100

    return pressure_pa / (DRY_AIR_GAS_CONSTANT * temperature_k)

def calculate_hub_wind(station_wind_kmh, shear_exponent):
    station_wind_ms = station_wind_kmh / 3.6

    return station_wind_ms * (HUB_HEIGHT_M / MEASUREMENT_HEIGHT_M) ** shear_exponent

def calculate_farm_power(hub_wind_ms, air_density, curve):
    # Standard density correction: the power curve is read at the wind
    # speed that carries the same energy in standard-density air
    equivalent_wind = hub_wind_ms * (air_density / STANDARD_AIR_DENSITY) ** (1 / 3)

    cut_in = curve["wind_speed_ms"].iloc[0]
    cut_out = curve["wind_speed_ms"].iloc[-1]

    turbine_power = np.interp(
        equivalent_wind,
        curve["wind_speed_ms"],
        curve["power_kw"]
    )

    turbine_power = np.where(
        (equivalent_wind < cut_in) | (equivalent_wind > cut_out),
        0,
        turbine_power
    )

    return turbine_power * NUMBER_OF_TURBINES * (1 - FARM_LOSSES)

def annual_energy_gwh(power_kw):
    # Mean power times the hours in a year; data gaps do not bias it
    return float(np.mean(power_kw)) * HOURS_PER_YEAR / 1e6

def calibrate_shear_exponent(weather, air_density, curve):
    def energy_for(exponent):
        hub_wind = calculate_hub_wind(weather["station_wind_kmh"], exponent)
        return annual_energy_gwh(
            calculate_farm_power(hub_wind, air_density, curve)
        )

    low, high = SHEAR_SEARCH_RANGE

    if not energy_for(low) < TARGET_ANNUAL_GWH < energy_for(high):
        raise ValueError(
            "Target yearly output cannot be reached within the shear "
            "exponent search range."
        )

    for _ in range(60):
        middle = (low + high) / 2

        if energy_for(middle) < TARGET_ANNUAL_GWH:
            low = middle
        else:
            high = middle

    exponent = (low + high) / 2
    plausible_low, plausible_high = SHEAR_PLAUSIBLE_RANGE

    if not plausible_low <= exponent <= plausible_high:
        raise ValueError(
            f"Calibrated shear exponent {exponent:.3f} is outside the "
            f"plausible range {SHEAR_PLAUSIBLE_RANGE}."
        )

    return exponent

def build_wind_generation(weather, air_density, curve, shear_exponent):
    hub_wind = calculate_hub_wind(weather["station_wind_kmh"], shear_exponent)

    generation = pd.DataFrame({
        "station_wind_kmh": weather["station_wind_kmh"],
        "hub_wind_ms": hub_wind,
        "air_density_kgm3": air_density,
        "power_kw": calculate_farm_power(hub_wind, air_density, curve),
        "wind_spike_replaced": weather["wind_spike_replaced"]
    })

    generation["capacity_factor"] = generation["power_kw"] / FARM_CAPACITY_KW

    return generation.round(4).reset_index()

def validate_generation(generation, time_table):
    if generation.isna().any().any():
        raise ValueError("Wind generation table contains missing values.")

    if generation["timestamp"].duplicated().any():
        raise ValueError("Wind generation table contains duplicate timestamps.")

    if not generation["timestamp"].is_monotonic_increasing:
        raise ValueError("Wind generation timestamps are not sorted.")

    if (generation["power_kw"] < 0).any():
        raise ValueError("Negative power values found.")

    if (generation["power_kw"] > FARM_CAPACITY_KW).any():
        raise ValueError("Power exceeds the farm's installed capacity.")

    # Every row must join to a time slot that has readings
    slots_with_readings = time_table.loc[time_table["has_readings"], "timestamp"]

    if not generation["timestamp"].isin(slots_with_readings).all():
        raise ValueError("Some timestamps do not match the time table.")

    if len(generation) != len(slots_with_readings):
        raise ValueError("Generation rows do not match time slots with readings.")

def export_dataset(df, output_path):
    output_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(output_path, index=False)

def verify_export(file_path, expected_df):
    exported_df = pd.read_csv(file_path, parse_dates=["timestamp"])

    if exported_df.shape != expected_df.shape:
        raise ValueError("Exported dataset dimensions do not match.")

    if exported_df.isna().any().any():
        raise ValueError("Exported dataset contains missing values.")

def build_sensitivity(weather, air_density, curve, shear_exponent):
    rows = []

    for exponent in [TEXTBOOK_SHEAR_EXPONENT, shear_exponent]:
        hub_wind = calculate_hub_wind(weather["station_wind_kmh"], exponent)
        power = calculate_farm_power(hub_wind, air_density, curve)

        rows.append({
            "shear_exponent": round(exponent, 3),
            "annual_energy_gwh": round(annual_energy_gwh(power), 1),
            "capacity_factor_pct": round(
                float(np.mean(power)) / FARM_CAPACITY_KW * 100, 1
            ),
            "min_power_kw": round(float(np.min(power))),
            "p15_power_kw": round(float(np.percentile(power, 15)))
        })

    return rows

def generate_report(generation, spikes, shear_exponent, sensitivity, output_path):
    power = generation["power_kw"]

    share_below = {
        name: round(float((power < value).mean() * 100), 2)
        for name, value in BRIEF_THRESHOLDS_KW.items()
    }

    report = {
        "records": len(generation),
        "first_timestamp": str(generation["timestamp"].min()),
        "last_timestamp": str(generation["timestamp"].max()),
        "farm_capacity_kw": FARM_CAPACITY_KW,
        "stations_used": FARM_STATIONS,
        "measurement_height_m_assumed": MEASUREMENT_HEIGHT_M,
        "hub_height_m": HUB_HEIGHT_M,
        "farm_losses_assumed": FARM_LOSSES,
        "target_annual_energy_gwh": round(TARGET_ANNUAL_GWH, 2),
        "calibrated_shear_exponent": round(shear_exponent, 4),
        "annual_energy_gwh": round(annual_energy_gwh(power), 2),
        "capacity_factor_pct": round(float(power.mean()) / FARM_CAPACITY_KW * 100, 2),
        "power_kw_min": round(float(power.min()), 1),
        "power_kw_mean": round(float(power.mean()), 1),
        "power_kw_max": round(float(power.max()), 1),
        "power_kw_p5": round(float(power.quantile(0.05)), 1),
        "power_kw_p15": round(float(power.quantile(0.15)), 1),
        "pct_time_below_brief_thresholds": share_below,
        "wind_spikes_replaced_all_stations": int(spikes.sum().sum()),
        "wind_spikes_replaced_farm_stations": {
            station: int(spikes[station].sum()) for station in FARM_STATIONS
        },
        "sensitivity": sensitivity
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)

    with open(output_path, "w", encoding="utf-8") as file:
        json.dump(report, file, indent=4)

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

def plot_power_curve(generation, curve, output_path):
    fig, ax = plt.subplots(figsize=(10, 5))

    # Where the farm actually operates: distribution of hub-height wind,
    # density-corrected so it matches the curve's axis
    equivalent_wind = generation["hub_wind_ms"] * (
        generation["air_density_kgm3"] / STANDARD_AIR_DENSITY
    ) ** (1 / 3)

    histogram_ax = ax.twinx()
    histogram_ax.hist(
        equivalent_wind,
        bins=60,
        color=SERIES_LIGHT_COLOR,
        alpha=0.6
    )
    histogram_ax.set_yticks([])
    histogram_ax.grid(False)
    histogram_ax.spines["right"].set_visible(False)

    ax.set_zorder(histogram_ax.get_zorder() + 1)
    ax.patch.set_visible(False)

    farm_mw = curve["power_kw"] * NUMBER_OF_TURBINES * (1 - FARM_LOSSES) / 1000
    curve_wind = [0] + list(curve["wind_speed_ms"]) + [curve["wind_speed_ms"].iloc[-1], 28]
    curve_mw = [0] + list(farm_mw) + [0, 0]

    ax.plot(curve_wind, curve_mw, color=SERIES_COLOR, linewidth=2.2)
    ax.set_xlabel("Hub-height wind speed (m/s), standard air density")
    ax.set_ylabel("Farm output (MW, after losses)")
    ax.set_xlim(0, 28)
    ax.set_ylim(0, FARM_CAPACITY_KW / 1000 * 1.05)

    ax.annotate(
        "cut-in", (curve["wind_speed_ms"].iloc[0], 0),
        textcoords="offset points", xytext=(0, 10), ha="center",
        fontsize=9, color=SECONDARY_INK
    )
    ax.annotate(
        "cut-out", (curve["wind_speed_ms"].iloc[-1], farm_mw.iloc[-1]),
        textcoords="offset points", xytext=(-4, 6), ha="right",
        fontsize=9, color=SECONDARY_INK
    )
    ax.text(
        0.99, 0.04,
        "Shaded: distribution of density-corrected hub-height wind in the dataset",
        transform=ax.transAxes, ha="right", fontsize=9, color=SECONDARY_INK
    )

    add_title(fig, "Vader Piet farm power curve (10 × V90-3.0 MW)")
    fig.tight_layout()

    save_figure(fig, output_path)

def plot_daily_output(generation, gaps, output_path):
    daily = (
        generation.set_index("timestamp")["power_kw"]
        .resample("D")
        .mean() / 1000
    )
    weekly = daily.rolling(7, min_periods=4).mean()

    fig, ax = plt.subplots(figsize=(11, 4.5))

    for _, gap in gaps.drop_duplicates(["gap_start", "gap_end"]).iterrows():
        ax.axvspan(gap["gap_start"], gap["gap_end"], color=GAP_SHADE_COLOR, zorder=0)

    ax.plot(daily.index, daily, color=SERIES_LIGHT_COLOR, linewidth=1, label="Daily mean")
    ax.plot(weekly.index, weekly, color=SERIES_COLOR, linewidth=2, label="7-day mean")

    mean_mw = generation["power_kw"].mean() / 1000
    ax.axhline(mean_mw, color=SECONDARY_INK, linewidth=1, linestyle="--")
    ax.annotate(
        f"mean {mean_mw:.1f} MW", (daily.index[-1], mean_mw),
        textcoords="offset points", xytext=(0, 32), ha="right",
        fontsize=9, color=SECONDARY_INK
    )

    ax.set_ylabel("Farm output (MW)")
    ax.set_ylim(0, FARM_CAPACITY_KW / 1000)
    ax.legend(loc="lower right", frameon=False)
    ax.text(
        0.01, 0.04, "Grey bands: periods with no weather readings",
        transform=ax.transAxes, fontsize=9, color=SECONDARY_INK
    )

    add_title(fig, "Estimated Vader Piet output over the dataset period")
    fig.tight_layout()

    save_figure(fig, output_path)

def plot_output_distribution(generation, output_path):
    power_mw = generation["power_kw"] / 1000

    fig, ax = plt.subplots(figsize=(10, 5))
    ax.hist(power_mw, bins=60, color=SERIES_COLOR, alpha=0.85)

    lines = [
        (0.5, "RF-06 rule: 500 kW", ALERT_COLOR),
        (0.15 * FARM_CAPACITY_KW / 1000, "15% of capacity", ALERT_COLOR),
        (power_mw.quantile(0.05), "P5", WARNING_COLOR),
        (power_mw.quantile(0.15), "P15", WARNING_COLOR),
        (0.40 * FARM_CAPACITY_KW / 1000, "40% of capacity", SECONDARY_INK)
    ]

    top = ax.get_ylim()[1]

    for index, (value, label, color) in enumerate(lines):
        ax.axvline(value, color=color, linewidth=1.4, linestyle="--")
        ax.annotate(
            f"{label}\n{value:.1f} MW", (value, top * (0.95 - 0.14 * index)),
            textcoords="offset points", xytext=(4, 0), fontsize=8.5,
            color=color, va="top"
        )

    ax.set_xlabel("Farm output (MW), 5-minute readings")
    ax.set_ylabel("Number of readings")
    ax.set_xlim(0, FARM_CAPACITY_KW / 1000)

    add_title(fig, "Distribution of farm output and the brief's alert thresholds")
    fig.tight_layout()

    save_figure(fig, output_path)


project_root = Path(__file__).resolve().parent.parent

cleaned_path = project_root / "data/processed/aruba_weather_cleaned.csv"
curve_path = project_root / "data/raw/wind/v90_3000_power_curve.csv"
sources_path = project_root / "data/raw/wind/wind_sources.json"
time_path = project_root / "data/model/time.csv"
gaps_path = project_root / "data/model/data_gaps.csv"
output_dir = project_root / "data/processed/wind"
figures_dir = project_root / "reports/figures"

# Load inputs
check_against_scraped_sources(sources_path)
weather_readings = load_cleaned_dataset(cleaned_path)
power_curve = load_power_curve(curve_path)
time_table = load_time_table(time_path)
data_gaps = pd.read_csv(gaps_path, parse_dates=["gap_start", "gap_end"])

check_farm_stations(weather_readings)

# Anomaly step: replace station wind spikes using same-time readings
cleaned_wind, wind_spikes = find_wind_spikes(weather_readings)

# Weather at the farm
farm_weather = build_farm_weather(weather_readings, cleaned_wind, wind_spikes)
air_density = calculate_air_density(farm_weather)

# Calibrate the hub-height scaling to the farm's published yearly output
shear_exponent = calibrate_shear_exponent(farm_weather, air_density, power_curve)

# Build and check the wind generation table
wind_generation = build_wind_generation(
    farm_weather, air_density, power_curve, shear_exponent
)
validate_generation(wind_generation, time_table)

# Export
output_path = output_dir / "vader_piet_power.csv"
export_dataset(wind_generation, output_path)
verify_export(output_path, wind_generation)

sensitivity = build_sensitivity(farm_weather, air_density, power_curve, shear_exponent)
generate_report(
    wind_generation,
    wind_spikes,
    shear_exponent,
    sensitivity,
    output_dir / "wind_power_report.json"
)

# Figures
apply_chart_style()

plot_power_curve(wind_generation, power_curve, figures_dir / "wind_power_curve.png")
plot_daily_output(wind_generation, data_gaps, figures_dir / "wind_daily_output.png")
plot_output_distribution(wind_generation, figures_dir / "wind_output_distribution.png")

print("Wind power dataset built successfully. Dataset, report and figures exported.")
