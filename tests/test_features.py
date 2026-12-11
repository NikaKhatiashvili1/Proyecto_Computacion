import numpy as np
import pandas as pd
import pytest

from conftest import load_definitions


@pytest.fixture(scope="module")
def features_module():
    return load_definitions("build_features.py")


def make_timeline(slots=200, gap=(100, 110)):
    # A regular five-minute timeline with distinct values, and a gap
    # (empty slots) where no readings exist
    timestamps = pd.date_range("2026-01-01", periods=slots, freq="5min", tz="UTC")
    step = np.arange(slots, dtype=float)

    timeline = pd.DataFrame({
        "power_kw": 10000 + step * 10,
        "hub_wind_ms": 9 + step / 1000,
        "air_density_kgm3": 1.17 + step / 1e6,
        "island_wind_kmh": 24 + step / 100,
        "wind_direction_deg": 45 + (step % 10)
    }, index=pd.Index(timestamps, name="timestamp"))

    if gap:
        timeline.iloc[gap[0]:gap[1]] = np.nan

    return timeline


def test_lags_and_targets_point_to_the_right_times(features_module):
    timeline = make_timeline(gap=None)
    features = features_module["build_features"](timeline).set_index("timestamp")
    power = timeline["power_kw"]

    t = features.index[50]
    assert features.loc[t, "power_kw"] == power[t]
    assert features.loc[t, "power_lag_5min"] == power[t - pd.Timedelta(minutes=5)]
    assert features.loc[t, "power_lag_60min"] == power[t - pd.Timedelta(minutes=60)]
    assert features.loc[t, "target_power_15min"] == power[t + pd.Timedelta(minutes=15)]
    assert features.loc[t, "target_power_20min"] == power[t + pd.Timedelta(minutes=20)]
    assert features.loc[t, "target_timestamp"] == t + pd.Timedelta(minutes=15)


def test_rolling_windows_and_trend(features_module):
    timeline = make_timeline(gap=None)
    features = features_module["build_features"](timeline).set_index("timestamp")
    power = timeline["power_kw"]

    t = features.index[50]
    last_15_min = power[t - pd.Timedelta(minutes=10):t]
    assert len(last_15_min) == 3
    assert features.loc[t, "power_rolling_mean_15min"] == pytest.approx(last_15_min.mean())
    assert features.loc[t, "power_rolling_max_15min"] == last_15_min.max()
    assert features.loc[t, "power_change_15min"] == power[t] - power[t - pd.Timedelta(minutes=15)]


def test_rows_never_reach_across_a_gap(features_module):
    timeline = make_timeline(slots=200, gap=(100, 110))
    features = features_module["build_features"](timeline)

    gap_start = timeline.index[100]
    gap_end = timeline.index[109]

    # No row may need data from inside the gap: 60 minutes of history
    # behind it and 20 minutes of targets ahead of it
    reach_back = features["timestamp"] - pd.Timedelta(minutes=60)
    reach_ahead = features["timestamp"] + pd.Timedelta(minutes=20)
    overlaps = (reach_back <= gap_end) & (reach_ahead >= gap_start)

    assert not overlaps.any()
    assert not features.isna().any().any()


def test_row_count_matches_the_independent_count(features_module):
    timeline = make_timeline(slots=200, gap=(100, 110))
    features = features_module["build_features"](timeline)

    # 200 slots - 10 in the gap = 190 with data. Lost: 12 at the start,
    # 4 at the end, 4 before the gap and 12 after it
    assert len(features) == 190 - 12 - 4 - 4 - 12
    assert len(features) == features_module["expected_row_count"](timeline)

    features_module["validate_features"](features, timeline)


def test_validation_catches_a_wrong_lag(features_module):
    timeline = make_timeline()
    features = features_module["build_features"](timeline)
    features.loc[5, "power_lag_10min"] += 1

    with pytest.raises(ValueError, match="power_lag_10min"):
        features_module["validate_features"](features, timeline)


def test_validation_catches_missing_rows(features_module):
    timeline = make_timeline()
    features = features_module["build_features"](timeline).drop(index=[3])

    with pytest.raises(ValueError, match="rows"):
        features_module["validate_features"](features, timeline)


def test_leakage_check_passes_for_the_real_features(features_module):
    timeline = make_timeline(slots=300, gap=(200, 210))
    features = features_module["build_features"](timeline)

    features_module["validate_no_leakage"](features, timeline)


@pytest.mark.parametrize("leak", ["future_lag", "centred_window"])
def test_leakage_check_catches_a_feature_that_uses_the_future(features_module, monkeypatch, leak):
    honest_build = features_module["build_features"]

    def leaky_build(timeline):
        features = honest_build(timeline).set_index("timestamp")
        power = timeline["power_kw"]

        if leak == "future_lag":
            leaked = power.shift(-1)
        else:
            leaked = power.rolling(3, center=True).mean()

        features["leaky_feature"] = leaked.reindex(features.index)
        return features.dropna().reset_index()

    monkeypatch.setitem(features_module, "build_features", leaky_build)

    timeline = make_timeline(slots=300, gap=None)
    features = leaky_build(timeline)

    with pytest.raises(ValueError, match="leaky_feature"):
        features_module["validate_no_leakage"](features, timeline)


def test_wind_direction_is_averaged_as_vectors(features_module):
    timestamps = pd.to_datetime(["2026-01-01 00:00"] * 2, utc=True)
    weather = pd.DataFrame({
        "timestamp": timestamps,
        "station_code": features_module["FARM_STATIONS"],
        "wind_speed_kmh": [20.0, 30.0],
        "wind_direction_deg": [350.0, 10.0]
    })

    summary = features_module["summarise_weather"](weather)
    direction = summary["wind_direction_deg"].iloc[0]

    # 350° and 10° average to north (0°), not to 180°
    assert min(direction, 360 - direction) == pytest.approx(0, abs=1e-9)
    assert summary["island_wind_kmh"].iloc[0] == 25.0


def test_time_of_day_is_circular(features_module):
    timeline = make_timeline(slots=400, gap=None)
    features = features_module["build_features"](timeline).set_index("timestamp")

    def point(time):
        t = pd.Timestamp(time, tz="UTC")
        return np.array([features.loc[t, "time_of_day_sin"], features.loc[t, "time_of_day_cos"]])

    midnight = point("2026-01-02 00:00")

    # 23:55 is as close to midnight as 00:05 is
    assert np.linalg.norm(point("2026-01-01 23:55") - midnight) == pytest.approx(
        np.linalg.norm(point("2026-01-02 00:05") - midnight)
    )
    # and midnight is the same point every day
    assert np.allclose(point("2026-01-01 12:00"), -midnight)


def test_timeline_rejects_an_irregular_time_table(features_module):
    times = pd.to_datetime(["2026-01-01 00:00", "2026-01-01 00:05", "2026-01-01 00:15"], utc=True)
    time_table = pd.DataFrame({"timestamp": times})
    generation = pd.DataFrame({
        "timestamp": times, "power_kw": 1.0, "hub_wind_ms": 1.0, "air_density_kgm3": 1.2
    })

    with pytest.raises(ValueError, match="five-minute"):
        features_module["build_timeline"](time_table, generation, pd.DataFrame())


def test_feature_list_excludes_targets_and_times(features_module):
    features = features_module["build_features"](make_timeline(gap=None))
    inputs = features_module["feature_columns"](features)

    assert not any(column.startswith("target_") for column in inputs)
    assert "timestamp" not in inputs
    assert {"power_lag_5min", "power_lag_10min", "power_lag_15min", "power_lag_20min"} <= set(inputs)
