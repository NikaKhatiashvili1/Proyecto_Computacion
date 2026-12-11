import json

import numpy as np
import pandas as pd
import pytest

from conftest import WIND_DIR


@pytest.fixture(scope="module")
def curve(wind_model):
    return wind_model["load_power_curve"](WIND_DIR / "v90_3000_power_curve.csv")


def farm_power(wind_model, curve, hub_wind_ms, air_density=1.225):
    return wind_model["calculate_farm_power"](
        np.array([hub_wind_ms], dtype=float),
        np.array([air_density], dtype=float),
        curve
    )[0]


# Physical calculations

def test_hub_height_scaling(wind_model):
    # 36 km/h = 10 m/s at 10 m; power law up to 80 m
    hub = wind_model["calculate_hub_wind"](pd.Series([36.0]), 0.2)

    assert hub.iloc[0] == pytest.approx(10 * 8 ** 0.2)


def test_air_density_at_standard_conditions(wind_model):
    weather = pd.DataFrame({"temperature_c": [15.0], "pressure_hpa": [1013.25]})

    assert wind_model["calculate_air_density"](weather).iloc[0] == pytest.approx(1.225, abs=0.001)


def test_farm_power_on_the_curve(wind_model, curve):
    losses = 1 - wind_model["FARM_LOSSES"]

    # 10 m/s: 1,710 kW per turbine × 10 turbines, minus losses
    assert farm_power(wind_model, curve, 10.0) == pytest.approx(1710 * 10 * losses)
    # Full power between 16 and 25 m/s
    assert farm_power(wind_model, curve, 20.0) == pytest.approx(3000 * 10 * losses)


@pytest.mark.parametrize("wind", [0.0, 2.0, 3.0, 25.5, 30.0])
def test_no_power_below_cut_in_or_above_cut_out(wind_model, curve, wind):
    assert farm_power(wind_model, curve, wind) == 0


def test_lighter_air_gives_less_power(wind_model, curve):
    assert farm_power(wind_model, curve, 10.0, 1.17) < farm_power(wind_model, curve, 10.0, 1.225)


def test_power_never_exceeds_capacity(wind_model, curve):
    winds = np.linspace(0, 30, 301)
    power = wind_model["calculate_farm_power"](winds, np.full_like(winds, 1.3), curve)

    assert power.min() >= 0
    assert power.max() <= wind_model["FARM_CAPACITY_KW"]


def test_annual_energy(wind_model):
    # A constant 10 MW for a year is 87.6 GWh
    assert wind_model["annual_energy_gwh"](np.full(100, 10_000.0)) == pytest.approx(87.6)


# Anomaly step

def make_station_wind(spike_size=0.0):
    rng = np.random.default_rng(0)
    timestamps = pd.date_range("2026-01-01", periods=200, freq="5min", tz="UTC")
    base = 24 + rng.normal(0, 2, len(timestamps))
    offsets = {"S1": 0.0, "S2": -1.0, "S3": 5.0, "S4": 0.5}

    rows = []
    for code, offset in offsets.items():
        wind = base + offset + rng.normal(0, 1, len(timestamps))
        if code == "S2":
            wind[50] += spike_size
        rows.append(pd.DataFrame({"timestamp": timestamps, "station_code": code, "wind_speed_kmh": wind}))

    return pd.concat(rows, ignore_index=True), timestamps


def test_spike_is_replaced(wind_model):
    readings, timestamps = make_station_wind(spike_size=30.0)
    cleaned, spikes = wind_model["find_wind_spikes"](readings)

    assert spikes.loc[timestamps[50], "S2"]
    assert int(spikes.to_numpy().sum()) == 1

    original = readings.pivot(index="timestamp", columns="station_code", values="wind_speed_kmh")
    # Replacement is close to the other stations, not the spike
    assert abs(cleaned.loc[timestamps[50], "S2"] - original.loc[timestamps[50]].drop("S2").median()) < 6
    # Everything else is untouched
    assert cleaned.drop(index=timestamps[50]).equals(original.drop(index=timestamps[50]))


def test_normal_data_has_no_spikes(wind_model):
    readings, _ = make_station_wind(spike_size=0.0)
    _, spikes = wind_model["find_wind_spikes"](readings)

    assert int(spikes.to_numpy().sum()) == 0


# Calibration

def constant_weather(wind_kmh, rows=500):
    weather = pd.DataFrame({"station_wind_kmh": np.full(rows, wind_kmh)})
    density = pd.Series(np.full(rows, 1.2))

    return weather, density


def test_calibration_hits_the_target(wind_model, curve):
    weather, density = constant_weather(24.0)
    exponent = wind_model["calibrate_shear_exponent"](weather, density, curve)

    hub = wind_model["calculate_hub_wind"](weather["station_wind_kmh"], exponent)
    energy = wind_model["annual_energy_gwh"](wind_model["calculate_farm_power"](hub, density, curve))

    assert energy == pytest.approx(wind_model["TARGET_ANNUAL_GWH"], abs=0.01)
    low, high = wind_model["SHEAR_PLAUSIBLE_RANGE"]
    assert low <= exponent <= high


@pytest.mark.parametrize("wind_kmh", [5.0, 60.0])
def test_calibration_refuses_unreachable_or_implausible_targets(wind_model, curve, wind_kmh):
    weather, density = constant_weather(wind_kmh)

    with pytest.raises(ValueError):
        wind_model["calibrate_shear_exponent"](weather, density, curve)


# Checks on inputs and outputs

def test_scraped_sources_must_match(wind_model, tmp_path):
    good = json.loads((WIND_DIR / "wind_sources.json").read_text(encoding="utf-8"))
    path = tmp_path / "wind_sources.json"

    path.write_text(json.dumps(good), encoding="utf-8")
    wind_model["check_against_scraped_sources"](path)

    good["farm"]["hub_height_m"] = 100.0
    path.write_text(json.dumps(good), encoding="utf-8")
    with pytest.raises(ValueError, match="hub_height_m"):
        wind_model["check_against_scraped_sources"](path)

    with pytest.raises(FileNotFoundError):
        wind_model["check_against_scraped_sources"](tmp_path / "missing.json")


@pytest.mark.parametrize("content", [
    "wind_speed_ms,power_kw\n3,0\n10,1700\n16,2500\n",
    "wind_speed_ms,power_kw\n10,1700\n3,0\n16,3000\n",
    "wind_speed_ms,power_kw\n3,-5\n10,1700\n16,3000\n"
])
def test_bad_power_curve_file_rejected(wind_model, tmp_path, content):
    path = tmp_path / "curve.csv"
    path.write_text(content, encoding="utf-8")

    with pytest.raises(ValueError):
        wind_model["load_power_curve"](path)


def make_generation(timestamps, power):
    return pd.DataFrame({
        "timestamp": timestamps,
        "station_wind_kmh": 24.0,
        "hub_wind_ms": 10.0,
        "air_density_kgm3": 1.17,
        "power_kw": power,
        "wind_spike_replaced": False,
        "capacity_factor": np.asarray(power) / 30000
    })


@pytest.fixture
def time_table():
    timestamps = pd.date_range("2026-01-01", periods=4, freq="5min", tz="UTC")

    return pd.DataFrame({"timestamp": timestamps, "has_readings": [True, True, True, False]})


def test_valid_generation_accepted(wind_model, time_table):
    generation = make_generation(time_table["timestamp"][:3], [10000.0, 12000.0, 9000.0])

    wind_model["validate_generation"](generation, time_table)


@pytest.mark.parametrize("problem", ["above_capacity", "negative", "gap_slot", "missing_row", "duplicate"])
def test_invalid_generation_rejected(wind_model, time_table, problem):
    timestamps = time_table["timestamp"]
    power = [10000.0, 12000.0, 9000.0]
    generation = make_generation(timestamps[:3], power)

    if problem == "above_capacity":
        generation.loc[0, "power_kw"] = 31000.0
    elif problem == "negative":
        generation.loc[0, "power_kw"] = -1.0
    elif problem == "gap_slot":
        # Output for a time slot that has no weather readings
        generation = make_generation(timestamps[1:4], power)
    elif problem == "missing_row":
        generation = make_generation(timestamps[:2], power[:2])
    elif problem == "duplicate":
        generation = make_generation([timestamps[0], timestamps[0], timestamps[1]], power)

    with pytest.raises(ValueError):
        wind_model["validate_generation"](generation, time_table)
