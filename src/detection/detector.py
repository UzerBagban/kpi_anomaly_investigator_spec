"""Detection module for statistical KPI anomaly detection."""
from dataclasses import dataclass
from typing import List, Optional, Tuple, Union
import warnings

import numpy as np
import pandas as pd
from statsmodels.tools.sm_exceptions import ConvergenceWarning
from statsmodels.tsa.holtwinters import ExponentialSmoothing

from ..config import config

_SEASONAL_ALIASES = {"additive": "add", "multiplicative": "mul"}
_OUTPUT_COLUMNS = [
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


@dataclass
class AnomalyEvent:
    """Structured statistical anomaly event emitted by AnomalyDetector."""

    timestamp: str
    metric_name: str
    actual_value: float
    expected_value: float
    residual: float
    z_score: float
    is_anomaly: bool
    severity: str  # CRITICAL, MAJOR, MINOR, NONE


def _normalize_mode(value: Optional[str], allow_none: bool) -> Optional[str]:
    if value is None:
        if allow_none:
            return None
        raise ValueError("Mode cannot be None; expected 'add' or 'mul'.")
    if not isinstance(value, str):
        raise ValueError(f"Invalid mode {value!r}; expected string 'add' or 'mul'.")
    normalized = _SEASONAL_ALIASES.get(value.strip().lower(), value.strip().lower())
    if normalized not in {"add", "mul"}:
        raise ValueError(f"Unsupported mode {value!r}; expected 'add' or 'mul'.")
    return normalized


class AnomalyDetector:
    """Holt-Winters and causal rolling residual Z-score anomaly detector."""

    def __init__(
        self,
        z_threshold: float = config.detection.z_threshold,
        seasonal_periods: int = config.detection.seasonal_periods,
        min_sample_size: int = config.detection.min_sample_size,
        seasonal: str = "add",
        trend: Optional[str] = "add",
        damped_trend: bool = True,
    ) -> None:
        if isinstance(z_threshold, bool) or not isinstance(z_threshold, (int, float)):
            raise ValueError(f"z_threshold must be a positive number, got {z_threshold!r}.")
        if not np.isfinite(z_threshold) or z_threshold <= 0:
            raise ValueError(f"z_threshold must be > 0 and finite, got {z_threshold!r}.")

        if isinstance(seasonal_periods, bool) or not isinstance(seasonal_periods, int):
            raise ValueError(f"seasonal_periods must be an integer >= 2, got {seasonal_periods!r}.")
        if seasonal_periods < 2:
            raise ValueError(f"seasonal_periods must be >= 2, got {seasonal_periods!r}.")

        if isinstance(min_sample_size, bool) or not isinstance(min_sample_size, int):
            raise ValueError(f"min_sample_size must be an integer >= 0, got {min_sample_size!r}.")
        if min_sample_size < 0:
            raise ValueError(f"min_sample_size must be >= 0, got {min_sample_size!r}.")

        self.z_threshold: float = float(z_threshold)
        self.seasonal_periods: int = seasonal_periods
        self.min_sample_size: int = min_sample_size
        self.seasonal: str = _normalize_mode(seasonal, allow_none=False)  # type: ignore[assignment]
        self.trend: Optional[str] = _normalize_mode(trend, allow_none=True)
        self.damped_trend: bool = bool(damped_trend)

    def _classify_severity(self, abs_z: np.ndarray, is_anomaly: np.ndarray) -> np.ndarray:
        critical_cutoff = max(5.0, self.z_threshold + 2.5)
        major_cutoff = max(3.5, self.z_threshold + 1.0)
        conditions = [
            is_anomaly & (abs_z >= critical_cutoff),
            is_anomaly & (abs_z >= major_cutoff),
            is_anomaly,
        ]
        choices = ["CRITICAL", "MAJOR", "MINOR"]
        return np.select(conditions, choices, default="NONE")

    def _rolling_baseline(self, clean_values: pd.Series) -> pd.Series:
        window = max(2, self.seasonal_periods)
        hist = clean_values.shift(1)
        expected = hist.rolling(window=window, min_periods=2).mean().bfill()
        if expected.isna().any():
            expected = expected.fillna(hist.bfill()).fillna(clean_values)
        return expected

    def _fit_holtwinters(self, clean_values: pd.Series) -> Tuple[Optional[pd.Series], bool]:
        """Attempt Holt-Winters fit; returns (fitted_series_or_None, used_holtwinters)."""
        seasonal_mode = self.seasonal
        trend_mode = self.trend
        if np.any(clean_values.to_numpy(dtype=np.float64) <= 0.0):
            if seasonal_mode == "mul":
                seasonal_mode = "add"
            if trend_mode == "mul":
                trend_mode = "add"

        attempts = [
            ("estimated", trend_mode, self.damped_trend if trend_mode else False),
            ("heuristic", None, False),
        ]
        for init_method, attempt_trend, attempt_damped in attempts:
            try:
                with warnings.catch_warnings(record=True) as caught:
                    warnings.simplefilter("always", ConvergenceWarning)
                    model = ExponentialSmoothing(
                        clean_values,
                        trend=attempt_trend,
                        damped_trend=attempt_damped,
                        seasonal=seasonal_mode,
                        seasonal_periods=self.seasonal_periods,
                        initialization_method=init_method,
                    )
                    fit = model.fit(optimized=True)

                has_conv_warning = any(
                    issubclass(w.category, ConvergenceWarning) for w in caught
                )
                mle_retvals = getattr(fit, "mle_retvals", None)
                mle_success = True if mle_retvals is None else bool(getattr(mle_retvals, "success", True))
                fitted_arr = np.asarray(fit.fittedvalues, dtype=np.float64)

                if not has_conv_warning and mle_success and np.all(np.isfinite(fitted_arr)):
                    return pd.Series(fitted_arr, index=clean_values.index, dtype=np.float64), True
            except Exception:
                continue

        return None, False

    def fit_and_detect(
        self, series: pd.Series, volumes: Optional[pd.Series] = None
    ) -> pd.DataFrame:
        """Fit seasonal baseline and detect Z-score anomalies on a KPI time series."""
        if len(series) == 0:
            return pd.DataFrame(
                {
                    "actual": pd.Series(dtype=np.float64, index=series.index),
                    "expected": pd.Series(dtype=np.float64, index=series.index),
                    "residual": pd.Series(dtype=np.float64, index=series.index),
                    "rolling_std": pd.Series(dtype=np.float64, index=series.index),
                    "upper_bound": pd.Series(dtype=np.float64, index=series.index),
                    "lower_bound": pd.Series(dtype=np.float64, index=series.index),
                    "z_score": pd.Series(dtype=np.float64, index=series.index),
                    "is_anomaly": pd.Series(dtype=bool, index=series.index),
                    "severity": pd.Series(dtype=object, index=series.index),
                },
                index=series.index,
                columns=_OUTPUT_COLUMNS,
            )

        actual_arr = np.asarray(series.to_numpy(), dtype=np.float64)
        actual = pd.Series(actual_arr, index=series.index, dtype=np.float64)

        if len(actual) == 1:
            return pd.DataFrame(
                {
                    "actual": actual,
                    "expected": actual.copy(),
                    "residual": pd.Series([0.0], index=series.index, dtype=np.float64),
                    "rolling_std": pd.Series([1.0], index=series.index, dtype=np.float64),
                    "upper_bound": actual.copy(),
                    "lower_bound": actual.copy(),
                    "z_score": pd.Series([0.0], index=series.index, dtype=np.float64),
                    "is_anomaly": pd.Series([False], index=series.index, dtype=bool),
                    "severity": pd.Series(["NONE"], index=series.index, dtype=object),
                },
                index=series.index,
                columns=_OUTPUT_COLUMNS,
            )

        finite_mask = np.isfinite(actual_arr)
        finite_count = int(np.sum(finite_mask))
        is_constant = finite_count > 0 and bool(
            np.all(actual_arr[finite_mask] == actual_arr[finite_mask][0])
        )

        if finite_count < 2 or is_constant:
            if finite_count >= 1:
                fill_val = float(actual_arr[finite_mask][0])
                expected_arr = np.full(len(actual), fill_val, dtype=np.float64)
            else:
                expected_arr = actual_arr.copy()
            expected = pd.Series(expected_arr, index=series.index, dtype=np.float64)
            residual = actual - expected
            rolling_std = pd.Series(1.0, index=series.index, dtype=np.float64)
            upper_bound = expected + self.z_threshold * rolling_std
            lower_bound = expected - self.z_threshold * rolling_std
            z_score = pd.Series(0.0, index=series.index, dtype=np.float64)
            is_anomaly = pd.Series(False, index=series.index, dtype=bool)
            severity = pd.Series("NONE", index=series.index, dtype=object)
            return pd.DataFrame(
                {
                    "actual": actual,
                    "expected": expected,
                    "residual": residual,
                    "rolling_std": rolling_std,
                    "upper_bound": upper_bound,
                    "lower_bound": lower_bound,
                    "z_score": z_score,
                    "is_anomaly": is_anomaly,
                    "severity": severity,
                },
                index=series.index,
                columns=_OUTPUT_COLUMNS,
            )

        # Clean RangeIndex float64 copy prevents statsmodels DatetimeIndex freq warnings
        raw_clean = np.where(finite_mask, actual_arr, np.nan)
        clean_values = (
            pd.Series(raw_clean, dtype=np.float64)
            .interpolate(method="linear")
            .ffill()
            .bfill()
        )

        used_holtwinters = False
        expected_clean: Optional[pd.Series] = None
        if len(clean_values) >= 2 * self.seasonal_periods and self.seasonal_periods >= 2:
            expected_clean, used_holtwinters = self._fit_holtwinters(clean_values)

        if expected_clean is None:
            expected_clean = self._rolling_baseline(clean_values)
            used_holtwinters = False

        expected = pd.Series(expected_clean.to_numpy(dtype=np.float64), index=series.index, dtype=np.float64)
        residual = actual - expected

        # Use NaN on non-finite actual rows when estimating rolling residual std so +/-inf does not poison std
        resid_for_std = pd.Series(
            np.where(finite_mask, residual.to_numpy(dtype=np.float64), np.nan),
            index=series.index,
            dtype=np.float64,
        )
        hist_resid = resid_for_std.shift(1)
        min_p = max(2, min(6, self.seasonal_periods)) if used_holtwinters else 2
        rolling_std = hist_resid.rolling(
            window=max(2, self.seasonal_periods), min_periods=min_p
        ).std().bfill()

        std_arr = rolling_std.to_numpy(dtype=np.float64)
        std_arr = np.where(~np.isfinite(std_arr) | (std_arr <= 0.0), 1.0, std_arr)
        rolling_std = pd.Series(std_arr, index=series.index, dtype=np.float64)

        resid_arr = residual.to_numpy(dtype=np.float64)
        z_arr = np.where(
            finite_mask & (resid_arr == 0.0),
            0.0,
            resid_arr / std_arr,
        )
        z_score = pd.Series(z_arr, index=series.index, dtype=np.float64)

        upper_bound = expected + self.z_threshold * rolling_std
        lower_bound = expected - self.z_threshold * rolling_std

        abs_z = np.abs(z_arr)
        anomaly_mask = finite_mask & np.isfinite(abs_z) & (abs_z > self.z_threshold)

        if volumes is not None:
            aligned_volumes = pd.to_numeric(volumes.reindex(series.index), errors="coerce")
            low_volume_mask = aligned_volumes.isna().to_numpy() | (
                aligned_volumes.to_numpy(dtype=np.float64) < self.min_sample_size
            )
            anomaly_mask = anomaly_mask & (~low_volume_mask)

        is_anomaly = pd.Series(anomaly_mask, index=series.index, dtype=bool)
        severity = pd.Series(
            self._classify_severity(abs_z, anomaly_mask),
            index=series.index,
            dtype=object,
        )

        return pd.DataFrame(
            {
                "actual": actual,
                "expected": expected,
                "residual": residual,
                "rolling_std": rolling_std,
                "upper_bound": upper_bound,
                "lower_bound": lower_bound,
                "z_score": z_score,
                "is_anomaly": is_anomaly,
                "severity": severity,
            },
            index=series.index,
            columns=_OUTPUT_COLUMNS,
        )

    def extract_events(
        self,
        detection_df: pd.DataFrame,
        metric_name: str,
        timestamps: Optional[Union[pd.Series, pd.Index]] = None,
        only_anomalies: bool = True,
    ) -> List[AnomalyEvent]:
        """Convert detection output rows into structured AnomalyEvent instances."""
        if detection_df.empty:
            return []

        if timestamps is not None:
            if len(timestamps) != len(detection_df):
                raise ValueError(
                    f"timestamps length ({len(timestamps)}) must match detection_df length ({len(detection_df)})."
                )
            ts_values = list(timestamps)
        else:
            ts_values = list(detection_df.index)

        events: List[AnomalyEvent] = []
        for idx_pos in range(len(detection_df)):
            row = detection_df.iloc[idx_pos]
            is_anom = bool(row["is_anomaly"])
            if only_anomalies and not is_anom:
                continue
            events.append(
                AnomalyEvent(
                    timestamp=str(ts_values[idx_pos]),
                    metric_name=metric_name,
                    actual_value=float(row["actual"]),
                    expected_value=float(row["expected"]),
                    residual=float(row["residual"]),
                    z_score=float(row["z_score"]),
                    is_anomaly=is_anom,
                    severity=str(row["severity"]),
                )
            )
        return events

    def detect_events(
        self,
        series: pd.Series,
        metric_name: str,
        volumes: Optional[pd.Series] = None,
        timestamps: Optional[Union[pd.Series, pd.Index]] = None,
    ) -> List[AnomalyEvent]:
        """Run detection on a KPI series and return emitted AnomalyEvent instances."""
        detection_df = self.fit_and_detect(series, volumes=volumes)
        return self.extract_events(
            detection_df,
            metric_name=metric_name,
            timestamps=timestamps,
            only_anomalies=True,
        )
