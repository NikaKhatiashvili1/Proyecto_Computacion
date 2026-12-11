import numpy as np
import pandas as pd
import pytest

from conftest import load_definitions

REPOSITORY_DIR = __import__("pathlib").Path(__file__).resolve().parent.parent
MODEL_PATH = REPOSITORY_DIR / "modelo_aruba_energia.pkl"


@pytest.fixture(scope="module")
def training():
    return load_definitions("train_model.py")


@pytest.fixture(scope="module")
def evaluation():
    return load_definitions("evaluate_model.py")


def make_table(days=40, seed=0):
    # A small feature table with the same layout as wind_features.csv:
    # a random-walk output, two inputs and targets 15 and 20 min ahead
    rng = np.random.default_rng(seed)
    timestamps = pd.date_range("2026-01-01", periods=days * 288, freq="5min", tz="UTC")
    power = 12000 + np.cumsum(rng.normal(0, 50, len(timestamps)))

    table = pd.DataFrame({"timestamp": timestamps, "power_kw": power})
    table["power_lag_5min"] = table["power_kw"].shift(1)
    table["hub_wind_ms"] = 8 + rng.normal(0, 0.5, len(table))
    table["target_power_15min"] = table["power_kw"].shift(-3)
    table["target_power_20min"] = table["power_kw"].shift(-4)
    table["target_timestamp"] = table["timestamp"] + pd.Timedelta(minutes=15)

    return table.dropna().reset_index(drop=True)


FEATURES = ["power_kw", "power_lag_5min", "hub_wind_ms"]


# Chronological split

def test_periods_are_in_time_order(training):
    periods, validation_start, test_start = training["split_chronologically"](make_table())

    training["check_split"](periods, validation_start, test_start)

    assert periods["train"]["timestamp"].max() < periods["validation"]["timestamp"].min()
    assert periods["validation"]["timestamp"].max() < periods["test"]["timestamp"].min()


def test_test_period_is_the_last_fifth(training):
    table = make_table()
    periods, _, _ = training["split_chronologically"](table)

    assert len(periods["test"]) == pytest.approx(len(table) * 0.2, abs=1)


def test_validation_is_the_four_weeks_before_the_test(training):
    periods, validation_start, test_start = training["split_chronologically"](make_table())

    assert test_start - validation_start == pd.Timedelta(days=28)


def test_no_training_target_reaches_the_next_period(training):
    periods, validation_start, test_start = training["split_chronologically"](make_table())
    horizon = pd.Timedelta(minutes=20)

    assert (periods["train"]["timestamp"] + horizon).max() < validation_start
    assert (periods["validation"]["timestamp"] + horizon).max() < test_start
    assert (periods["train_and_validation"]["timestamp"] + horizon).max() < test_start


def test_buffer_drops_four_rows_before_each_boundary(training):
    table = make_table()
    periods, validation_start, test_start = training["split_chronologically"](table)

    before_test = table[table["timestamp"] < test_start]
    dropped = len(before_test) - len(periods["train_and_validation"])

    # Targets 20 min ahead: rows at -20, -15, -10 and -5 min are dropped
    assert dropped == 4


def test_overlapping_periods_are_rejected(training):
    periods, validation_start, test_start = training["split_chronologically"](make_table())

    shuffled = dict(periods)
    shuffled["train"] = pd.concat([periods["train"], periods["test"].head(5)])

    with pytest.raises(ValueError, match="overlap"):
        training["check_split"](shuffled, validation_start, test_start)


def test_empty_period_is_rejected(training):
    periods, validation_start, test_start = training["split_chronologically"](make_table())

    periods = dict(periods)
    periods["train_and_validation"] = periods["train_and_validation"].iloc[0:0]

    with pytest.raises(ValueError):
        training["check_split"](periods, validation_start, test_start)


# Targets, baselines and scores

def test_models_learn_the_change(training):
    table = make_table()
    change = training["change_target"](table, "target_power_15min")

    assert np.allclose(change, table["target_power_15min"] - table["power_kw"])


def test_prediction_adds_the_change_to_current_output(training):
    class FixedChange:
        def predict(self, rows):
            return np.full(len(rows), 250.0)

    table = make_table().head(10)
    predicted = training["predict_power"](FixedChange(), table, FEATURES)

    assert np.allclose(predicted, table["power_kw"] + 250)


def test_horizon_is_read_from_the_target_name(training):
    assert training["horizon_of"]("target_power_15min") == 15
    assert training["horizon_of"]("target_power_5min") == 5


def test_yesterday_baseline_looks_up_one_day_earlier(training):
    table = make_table()
    power_by_time = table.set_index("timestamp")["power_kw"]
    rows = table.iloc[[400, 900]]

    values = training["yesterday_baseline"](rows, 15, power_by_time)
    expected = power_by_time[rows["timestamp"] + pd.Timedelta(minutes=15) - pd.Timedelta(days=1)]

    assert np.allclose(values, expected)


def test_yesterday_baseline_fails_without_history(training):
    table = make_table()
    power_by_time = table.set_index("timestamp")["power_kw"]

    with pytest.raises(ValueError, match="missing"):
        training["yesterday_baseline"](table.head(5), 15, power_by_time)


def test_skill_is_zero_for_persistence_and_100_for_perfect(training):
    actual = np.array([10.0, 12.0, 11.0, 15.0])
    persistence = np.array([9.0, 10.0, 12.0, 11.0])
    persistence_rmse = float(np.sqrt(np.mean((persistence - actual) ** 2)))

    assert training["score"](actual, persistence, persistence_rmse)["skill_vs_persistence_pct"] == 0
    assert training["score"](actual, actual, persistence_rmse)["skill_vs_persistence_pct"] == 100


def test_skill_is_negative_when_worse_than_persistence(training):
    actual = np.array([10.0, 12.0, 11.0, 15.0])
    persistence_rmse = 1.0

    worse = training["score"](actual, actual + 2, persistence_rmse)

    assert worse["skill_vs_persistence_pct"] == -100


# Alerts

def test_thresholds_are_training_percentiles(training):
    fit_data = pd.DataFrame({"power_kw": np.arange(1, 101, dtype=float)})
    thresholds = training["alert_thresholds"](fit_data)

    # Rounded to 0.1 kW
    assert thresholds["moderate_kw"] == pytest.approx(np.percentile(fit_data["power_kw"], 15), abs=0.1)
    assert thresholds["critical_kw"] == pytest.approx(np.percentile(fit_data["power_kw"], 5), abs=0.1)
    assert thresholds["dispatch_rule_kw"] == 500


def test_alert_counts(training):
    actual = np.array([100.0, 100.0, 900.0, 900.0])
    forecast = np.array([100.0, 900.0, 100.0, 900.0])

    result = training["evaluate_alerts"](actual, {"model": forecast}, {"level": 500})["level"]["model"]

    assert (result["hits"], result["missed"], result["false_alarms"]) == (1, 1, 1)
    assert result["hit_rate_pct"] == 50.0


# Determinism and the model file

def test_same_input_gives_the_same_prediction(training):
    table = make_table(days=10)

    first = training["fit"](training["make_models"]()["random_forest"], table, FEATURES, "target_power_15min")
    second = training["fit"](training["make_models"]()["random_forest"], table, FEATURES, "target_power_15min")

    assert np.array_equal(first.predict(table[FEATURES]), first.predict(table[FEATURES]))
    assert np.array_equal(first.predict(table[FEATURES]), second.predict(table[FEATURES]))


def test_forest_predicts_on_one_core(training):
    table = make_table(days=5)
    model = training["fit"](training["make_models"]()["random_forest"], table, FEATURES, "target_power_15min")

    assert model.get_params()["n_jobs"] == 1


def test_model_file_round_trip(training, tmp_path):
    table = make_table(days=10)
    model = training["fit"](training["make_models"]()["gradient_boosting"], table, FEATURES, "target_power_15min")
    predicted = training["predict_power"](model, table, FEATURES)

    bundle = training["build_bundle"](
        model, "gradient_boosting", FEATURES, "target_power_15min",
        {"dispatch_rule_kw": 500, "critical_kw": 1, "moderate_kw": 2}, table, {"rmse_kw": 1}
    )
    size = training["export_model"](bundle, tmp_path / "model.pkl", table, predicted)

    assert size > 0
    assert set(bundle) >= {"model", "feature_columns", "target", "horizon_minutes", "predicts", "thresholds_kw"}


def test_reloaded_model_must_predict_the_same(training, tmp_path):
    table = make_table(days=10)
    model = training["fit"](training["make_models"]()["linear_regression"], table, FEATURES, "target_power_15min")
    bundle = training["build_bundle"](model, "linear_regression", FEATURES, "target_power_15min", {}, table, {})

    with pytest.raises(ValueError, match="different predictions"):
        training["export_model"](bundle, tmp_path / "model.pkl", table, np.zeros(len(table)))


def test_oversized_model_file_is_rejected(training, tmp_path, monkeypatch):
    table = make_table(days=10)
    model = training["fit"](training["make_models"]()["linear_regression"], table, FEATURES, "target_power_15min")
    bundle = training["build_bundle"](model, "linear_regression", FEATURES, "target_power_15min", {}, table, {})
    predicted = training["predict_power"](model, table, FEATURES)

    monkeypatch.setitem(training, "MAX_MODEL_FILE_MB", 0)

    with pytest.raises(ValueError, match="too large"):
        training["export_model"](bundle, tmp_path / "model.pkl", table, predicted)


@pytest.mark.skipif(not MODEL_PATH.exists(), reason="Run train_model.py first")
def test_saved_model_file_is_usable():
    import joblib

    bundle = joblib.load(MODEL_PATH)

    assert bundle["horizon_minutes"] == 15
    assert bundle["predicts"] == "change_in_power_kw"
    assert len(bundle["feature_columns"]) == bundle["model"].n_features_in_
    assert bundle["thresholds_kw"]["critical_kw"] < bundle["thresholds_kw"]["moderate_kw"]

    row = pd.DataFrame([dict.fromkeys(bundle["feature_columns"], 0.0)])
    row["power_kw"] = 12000.0
    row["time_of_day_cos"] = 1.0

    first = bundle["model"].predict(row[bundle["feature_columns"]])
    second = bundle["model"].predict(row[bundle["feature_columns"]])

    assert np.array_equal(first, second)


# Evaluation

def test_reset_window_covers_forecasts_crossing_22h(evaluation):
    # The data jumps between 21:55 and 22:00, so forecasts made from
    # 21:45 to 21:55 (targets 22:00 to 22:10) cross it
    rows = pd.DataFrame({"timestamp": pd.to_datetime([
        "2026-07-01 21:40", "2026-07-01 21:45", "2026-07-01 21:55", "2026-07-01 22:00"
    ]).tz_localize("UTC")})

    crosses = evaluation["crosses_reset"](rows, 15)

    assert crosses.tolist() == [False, True, True, False]


def test_comparison_reports_skill(evaluation):
    actual = np.array([10.0, 20.0])
    result = evaluation["compare"](actual, actual, actual + 1)

    assert result["model_rmse_kw"] == 0
    assert result["skill_vs_persistence_pct"] == 100


def test_error_by_hour_uses_the_target_hour(evaluation):
    # A forecast made at 21:50 is for 22:05, so it counts in the 22:00 hour
    rows = pd.DataFrame({"timestamp": pd.to_datetime(["2026-07-01 21:50", "2026-07-01 10:00"]).tz_localize("UTC")})
    actual = np.array([100.0, 100.0])

    result = evaluation["evaluate_by_hour"](rows, actual, np.array([100.0, 110.0]), np.array([90.0, 90.0]), 15)

    assert result["22:00"]["rows"] == 1
    assert result["22:00"]["model_rmse_kw"] == 0
    assert result["10:00"]["model_rmse_kw"] == 10


def test_restart_statistics(evaluation):
    # Output is reset to 11,000 kW at 22:00 every day
    timestamps = pd.date_range("2026-01-01", periods=3 * 288, freq="5min", tz="UTC")
    rng = np.random.default_rng(1)
    power = 13000 + rng.normal(0, 500, len(timestamps))
    power[timestamps.hour * 60 + timestamps.minute == 22 * 60] = 11000

    rows = pd.DataFrame({"timestamp": timestamps, "power_kw": power})
    rows["target_power_15min"] = rows["power_kw"].shift(-3)
    rows = rows.dropna()

    result = evaluation["evaluate_restart"](rows, 15)

    assert result["days"] == 3
    assert result["output_at_22h_mean_kw"] == 11000
    assert result["output_at_22h_std_kw"] == 0
