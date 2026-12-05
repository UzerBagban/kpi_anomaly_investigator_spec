"""Unit and integration tests for Phase 2 Holt-Winters anomaly detection."""
import sqlite3
import warnings
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest
from statsmodels.tools.sm_exceptions import ConvergenceWarning

from src.detection import AnomalyDetector, AnomalyEvent


SCHEMA_COLUMNS = [
    "actual",
    "expected",
    "residual",
    "rolling_std",
    "upper_bound",
    "lower_bound",
    "z_score",
    "is_anomaly",
    "severity",
]


def _make_additive_series(n: int = 168, seasonal_periods: int = 24, seed: int = 42) -> pd.Series:
    rng = np.random.default_rng(seed)
    t = np.arange(n, dtype=np.float64)
    trend = 1000.0 + 1.5 * t
    seasonal = 120.0 * np.sin(2.0 * np.pi * t / seasonal_periods)
    noise = rng.normal(0.0, 5.0, size=n)
    idx = pd.date_range("2026-11-01", periods=n, freq="h")
    # Drop freq to ensure DatetimeIndex without .freq emits no ValueWarning
    idx = pd.DatetimeIndex(idx.to_numpy())
    return pd.Series(trend + seasonal + noise, index=idx)


def _make_multiplicative_series(n: int = 168, seasonal_periods: int = 24, seed: int = 7) -> pd.Series:
    rng = np.random.default_rng(seed)
    t = np.arange(n, dtype=np.float64)
    level = 500.0 + 2.0 * t
    seasonal_factor = 1.0 + 0.35 * np.sin(2.0 * np.pi * t / seasonal_periods)
    noise_factor = 1.0 + rng.normal(0.0, 0.015, size=n)
    idx = pd.date_range("2026-11-01", periods=n, freq="h")
    return pd.Series(level * seasonal_factor * noise_factor, index=idx)


def test_constructor_normalization_and_validation():
    det_add = AnomalyDetector(seasonal="additive", trend="multiplicative")
    assert det_add.seasonal == "add"
    assert det_add.trend == "mul"

    det_none_trend = AnomalyDetector(seasonal="multiplicative", trend=None)
    assert det_none_trend.seasonal == "mul"
    assert det_none_trend.trend is None

    with pytest.raises(ValueError):
        AnomalyDetector(seasonal="invalid")
    with pytest.raises(ValueError):
        AnomalyDetector(trend="invalid")
    with pytest.raises(ValueError):
        AnomalyDetector(z_threshold=0.0)
    with pytest.raises(ValueError):
        AnomalyDetector(z_threshold=-1.0)
    with pytest.raises(ValueError):
        AnomalyDetector(seasonal_periods=1)
    with pytest.raises(ValueError):
        AnomalyDetector(min_sample_size=-1)


def test_synthetic_additive_seasonal_and_trend():
    clean_series = _make_additive_series(n=168, seasonal_periods=24, seed=42)
    detector = AnomalyDetector(
        z_threshold=2.5,
        seasonal_periods=24,
        seasonal="add",
        trend="add",
        damped_trend=True,
    )

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        clean_df = detector.fit_and_detect(clean_series)

    assert list(clean_df.columns) == SCHEMA_COLUMNS
    assert clean_df.index.equals(clean_series.index)
    assert not any("ValueWarning" in str(w.category.__name__) for w in caught)
    assert not any(issubclass(w.category, ConvergenceWarning) for w in caught)

    clean_fpr = float(clean_df["is_anomaly"].mean())
    assert clean_fpr <= 0.05

    # Inject +6 sigma+ spike (CRITICAL) and -4 sigma drop (MAJOR)
    std_120 = float(clean_df["rolling_std"].iloc[120])
    std_150 = float(clean_df["rolling_std"].iloc[150])
    spiked = clean_series.copy()
    spiked.iloc[120] = float(clean_df["expected"].iloc[120]) + 7.0 * std_120
    spiked.iloc[150] = float(clean_df["expected"].iloc[150]) - 5.0 * std_150

    spiked_df = detector.fit_and_detect(spiked)
    assert spiked_df["is_anomaly"].iloc[120] == True
    assert spiked_df["severity"].iloc[120] == "CRITICAL"
    assert spiked_df["z_score"].iloc[120] >= 5.0

    assert spiked_df["is_anomaly"].iloc[150] == True
    assert spiked_df["severity"].iloc[150] == "MAJOR"
    assert 3.5 <= abs(spiked_df["z_score"].iloc[150]) < 5.0


def test_synthetic_multiplicative_seasonality():
    clean_series = _make_multiplicative_series(n=168, seasonal_periods=24, seed=7)
    detector = AnomalyDetector(
        z_threshold=2.5,
        seasonal_periods=24,
        seasonal="mul",
        trend="add",
        damped_trend=True,
    )
    clean_df = detector.fit_and_detect(clean_series)
    assert float(clean_df["is_anomaly"].mean()) <= 0.05

    spiked = clean_series.copy()
    spiked.iloc[130] *= 1.50
    spiked_df = detector.fit_and_detect(spiked)
    assert spiked_df["is_anomaly"].iloc[130] == True
    assert spiked_df["severity"].iloc[130] in {"MAJOR", "CRITICAL"}


def test_multiplicative_non_positive_fallback():
    base = _make_additive_series(n=72, seasonal_periods=24, seed=11)
    base = base - base.min() - 10.0  # Ensure <= 0 values exist
    assert (base <= 0.0).any()

    detector = AnomalyDetector(
        z_threshold=2.5,
        seasonal_periods=24,
        seasonal="mul",
        trend="mul",
        damped_trend=True,
    )
    res = detector.fit_and_detect(base)
    assert len(res) == len(base)
    assert list(res.columns) == SCHEMA_COLUMNS
    assert np.all(np.isfinite(res["expected"]))
    assert np.all(np.isfinite(res["z_score"]))


def test_short_single_empty_constant_and_nan_series():
    # Short-series (6-point smoke test style, < 2 * seasonal_periods)
    short_detector = AnomalyDetector(z_threshold=2.5, seasonal_periods=5)
    short_series = pd.Series([10.0, 10.2, 9.8, 10.1, 10.0, 25.0])
    short_df = short_detector.fit_and_detect(short_series)
    assert len(short_df) == 6
    assert short_df["is_anomaly"].iloc[-1] == True
    assert short_df["severity"].iloc[-1] == "CRITICAL"

    # Length == 1
    detector = AnomalyDetector(z_threshold=2.5, seasonal_periods=24)
    single_series = pd.Series([42.0], index=["2026-11-20 00:00:00"])
    single_df = detector.fit_and_detect(single_series)
    assert len(single_df) == 1
    assert single_df["actual"].iloc[0] == 42.0
    assert single_df["expected"].iloc[0] == 42.0
    assert single_df["residual"].iloc[0] == 0.0
    assert single_df["rolling_std"].iloc[0] == 1.0
    assert single_df["upper_bound"].iloc[0] == 42.0
    assert single_df["lower_bound"].iloc[0] == 42.0
    assert single_df["z_score"].iloc[0] == 0.0
    assert single_df["is_anomaly"].iloc[0] == False
    assert single_df["severity"].iloc[0] == "NONE"

    # Empty series
    empty_idx = pd.DatetimeIndex([], name="ts")
    empty_series = pd.Series([], dtype=float, index=empty_idx)
    empty_df = detector.fit_and_detect(empty_series)
    assert empty_df.empty
    assert list(empty_df.columns) == SCHEMA_COLUMNS
    assert empty_df.index.equals(empty_idx)
    assert detector.extract_events(empty_df, "empty_metric") == []

    # Constant series
    const_series = pd.Series(np.full(60, 100.0))
    const_df = detector.fit_and_detect(const_series)
    assert np.all(const_df["rolling_std"] >= 1.0)
    assert np.all(const_df["z_score"] == 0.0)
    assert not const_df["is_anomaly"].any()
    assert (const_df["severity"] == "NONE").all()

    # Series containing NaN and Inf rows
    nan_series = _make_additive_series(n=60, seasonal_periods=24, seed=99)
    nan_series.iloc[10] = np.nan
    nan_series.iloc[25] = np.inf
    nan_df = detector.fit_and_detect(nan_series)
    assert nan_df["is_anomaly"].iloc[10] == False
    assert nan_df["severity"].iloc[10] == "NONE"
    assert nan_df["is_anomaly"].iloc[25] == False
    assert nan_df["severity"].iloc[25] == "NONE"


def test_convergence_failure_retries_and_falls_back():
    series = _make_additive_series(n=60, seasonal_periods=24, seed=5)
    detector = AnomalyDetector(z_threshold=2.5, seasonal_periods=24)

    with patch("src.detection.detector.ExponentialSmoothing") as mock_es:
        mock_es.return_value.fit.side_effect = RuntimeError("forced optimizer error")
        res = detector.fit_and_detect(series)

    assert mock_es.call_count == 2
    assert mock_es.call_args_list[0].kwargs["initialization_method"] == "estimated"
    assert mock_es.call_args_list[1].kwargs["initialization_method"] == "heuristic"
    assert len(res) == len(series)
    assert np.all(np.isfinite(res["expected"]))
    assert np.all(np.isfinite(res["z_score"]))


def test_min_sample_size_suppression():
    base = [10.0, 10.1, 9.9, 10.0, 10.1]
    series = pd.Series(base + [30.0])
    detector = AnomalyDetector(z_threshold=2.5, seasonal_periods=5, min_sample_size=100)

    # volume=50 < 100 -> suppressed, numeric columns intact
    low_volumes = pd.Series([500, 500, 500, 500, 500, 50])
    low_res = detector.fit_and_detect(series, volumes=low_volumes)
    assert abs(low_res["z_score"].iloc[5]) > 2.5
    assert np.isfinite(low_res["expected"].iloc[5])
    assert np.isfinite(low_res["residual"].iloc[5])
    assert np.isfinite(low_res["upper_bound"].iloc[5])
    assert np.isfinite(low_res["lower_bound"].iloc[5])
    assert low_res["is_anomaly"].iloc[5] == False
    assert low_res["severity"].iloc[5] == "NONE"

    # NaN volume -> suppressed
    nan_volumes = pd.Series([500, 500, 500, 500, 500, np.nan])
    nan_res = detector.fit_and_detect(series, volumes=nan_volumes)
    assert abs(nan_res["z_score"].iloc[5]) > 2.5
    assert nan_res["is_anomaly"].iloc[5] == False
    assert nan_res["severity"].iloc[5] == "NONE"

    # volume=150 >= 100 -> flagged
    high_volumes = pd.Series([500, 500, 500, 500, 500, 150])
    high_res = detector.fit_and_detect(series, volumes=high_volumes)
    assert high_res["is_anomaly"].iloc[5] == True
    assert high_res["severity"].iloc[5] in {"MINOR", "MAJOR", "CRITICAL"}


def test_severity_threshold_boundaries():
    detector = AnomalyDetector(z_threshold=2.5, seasonal_periods=24)
    abs_z = np.array([2.5, 2.5001, 3.4999, 3.5, 4.9999, 5.0, 7.2])
    is_anom = abs_z > detector.z_threshold
    severities = detector._classify_severity(abs_z, is_anom)
    assert list(severities) == [
        "NONE",
        "MINOR",
        "MINOR",
        "MAJOR",
        "MAJOR",
        "CRITICAL",
        "CRITICAL",
    ]

    # Higher custom z_threshold raises dynamic cutoffs: max(3.5, z+1.0)=5.0, max(5.0, z+2.5)=6.5
    strict_detector = AnomalyDetector(z_threshold=4.0, seasonal_periods=24)
    abs_z_strict = np.array([4.0, 4.5, 5.0, 6.49, 6.5])
    is_anom_strict = abs_z_strict > strict_detector.z_threshold
    strict_severities = strict_detector._classify_severity(abs_z_strict, is_anom_strict)
    assert list(strict_severities) == ["NONE", "MINOR", "MAJOR", "MAJOR", "CRITICAL"]


def test_real_kpi_stream_db():
    db_path = Path(__file__).resolve().parents[1] / "data" / "kpi_metrics.db"
    assert db_path.exists(), f"Missing database at {db_path}"

    detector = AnomalyDetector(
        z_threshold=2.5,
        seasonal_periods=24,
        min_sample_size=100,
        seasonal="add",
        trend="add",
        damped_trend=True,
    )

    with sqlite3.connect(db_path) as conn:
        web_df = pd.read_sql_query(
            "SELECT timestamp, kpi_value, volume FROM kpi_stream "
            "WHERE metric_id = 'web_request_volume' ORDER BY timestamp ASC",
            conn,
        )
        fin_df = pd.read_sql_query(
            "SELECT timestamp, kpi_value, volume FROM kpi_stream "
            "WHERE metric_id = 'financial_trade_volume' ORDER BY timestamp ASC",
            conn,
        )

    assert len(web_df) == 169
    assert len(fin_df) == 168

    web_series = pd.Series(
        web_df["kpi_value"].to_numpy(dtype=np.float64),
        index=pd.Index(web_df["timestamp"], name="timestamp"),
    )
    web_volumes = pd.Series(
        web_df["volume"].to_numpy(dtype=np.float64),
        index=web_series.index,
    )
    web_res = detector.fit_and_detect(web_series, volumes=web_volumes)
    assert float(web_res["is_anomaly"].mean()) <= 0.05

    fin_series = pd.Series(
        fin_df["kpi_value"].to_numpy(dtype=np.float64),
        index=pd.Index(fin_df["timestamp"], name="timestamp"),
    )
    fin_volumes = pd.Series(
        fin_df["volume"].to_numpy(dtype=np.float64),
        index=fin_series.index,
    )
    fin_res = detector.fit_and_detect(fin_series, volumes=fin_volumes)
    assert fin_res.loc["2026-11-20 15:00:00", "is_anomaly"] == True
    assert fin_res.loc["2026-11-20 15:00:00", "severity"] == "CRITICAL"
    assert fin_res.loc["2026-11-23 14:00:00", "is_anomaly"] == True
    assert fin_res.loc["2026-11-23 14:00:00", "severity"] == "CRITICAL"

    events = detector.detect_events(
        fin_series,
        metric_name="financial_trade_volume",
        volumes=fin_volumes,
    )
    assert len(events) == int(fin_res["is_anomaly"].sum())
    assert all(isinstance(ev, AnomalyEvent) for ev in events)
    assert all(ev.metric_name == "financial_trade_volume" and ev.is_anomaly for ev in events)
    by_ts = {ev.timestamp: ev for ev in events}
    assert by_ts["2026-11-20 15:00:00"].severity == "CRITICAL"
    assert by_ts["2026-11-23 14:00:00"].severity == "CRITICAL"

    all_events = detector.extract_events(
        fin_res,
        metric_name="financial_trade_volume",
        timestamps=fin_df["timestamp"],
        only_anomalies=False,
    )
    assert len(all_events) == len(fin_df)
