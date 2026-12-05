"""Investigation module for safe, parallel dimensional SQL drill-down."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timedelta
import math
from pathlib import Path
import re
import sqlite3
import time
from typing import Any, Dict, FrozenSet, List, Optional, Sequence, Tuple
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from ..config import config

_SAFE_IDENTIFIER_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,63}$")
_SAFE_METRIC_ID_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_.\-]{0,127}$")
_MIN_SUPPORT_FLOOR = 100
_PROGRESS_HANDLER_STEPS = 1000

DEFAULT_ALLOWED_DIMENSIONS: FrozenSet[str] = frozenset(
    config.investigation.allowed_dimensions
)


class QueryTimeoutError(TimeoutError):
    """Raised when a read-only SQL query exceeds statement_timeout_seconds."""


@dataclass
class DimensionVarianceSlice:
    """Weighted variance attribution slice for a single dimension value."""

    dimension_name: str
    dimension_value: str
    expected_kpi: float
    actual_kpi: float
    delta: float
    volume: int
    variance_contribution_score: float


@dataclass
class TemporalBucket:
    """Hourly KPI summary returned by Stage 1 temporal localization."""

    time_bucket: str
    total_volume: int
    actual_kpi: float
    kpi_stddev: float
    sample_count: int


@dataclass
class TemporalLocalizationResult:
    """Stage 1 temporal localization summary around an incident timestamp."""

    metric_id: str
    incident_timestamp: str
    window_start: str
    window_end: str
    buckets: List[TemporalBucket]
    baseline_mean: float
    baseline_stddev: float
    incident_kpi: Optional[float]
    incident_volume: int
    peak_deviation_timestamp: Optional[str]
    peak_z_score: float


@dataclass
class InvestigationResult:
    """Combined Stage 1 temporal localization and Stage 2 dimensional slices."""

    localization: TemporalLocalizationResult
    slices: List[DimensionVarianceSlice]


class DrillDownEngine:
    """Constructs and executes safe, read-only parallel dimensional drill-downs."""

    def __init__(
        self,
        primary_dimensions: Optional[List[str]] = None,
        db_path: Optional[str] = None,
        min_sample_size: Optional[int] = None,
        max_drilldown_dimensions: Optional[int] = None,
        statement_timeout_seconds: Optional[float] = None,
        max_workers: int = 4,
        allowed_dimensions: Optional[Sequence[str]] = None,
    ) -> None:
        raw_dimensions = (
            list(primary_dimensions)
            if primary_dimensions is not None
            else list(config.investigation.primary_dimensions)
        )
        if not raw_dimensions:
            raise ValueError("primary_dimensions must contain at least one dimension.")

        base_allowlist = (
            self._validate_allowlist(allowed_dimensions)
            if allowed_dimensions is not None
            else DEFAULT_ALLOWED_DIMENSIONS
        )

        validated_primary: List[str] = []
        for dim in raw_dimensions:
            if not isinstance(dim, str) or not _SAFE_IDENTIFIER_RE.match(dim):
                raise ValueError(f"Invalid dimension identifier: {dim!r}")
            if dim not in base_allowlist:
                raise ValueError(
                    f"Unsupported dimension '{dim}'. Allowed: {sorted(base_allowlist)}"
                )
            if dim not in validated_primary:
                validated_primary.append(dim)

        self.primary_dimensions: List[str] = validated_primary
        self.allowed_dimensions: FrozenSet[str] = frozenset(validated_primary)
        self.db_path: str = db_path or config.db_path

        resolved_min_sample = (
            max(_MIN_SUPPORT_FLOOR, config.detection.min_sample_size)
            if min_sample_size is None
            else min_sample_size
        )
        self.min_sample_size: int = self._validate_min_sample_size(resolved_min_sample)

        resolved_max_dims = (
            config.investigation.max_drilldown_dimensions
            if max_drilldown_dimensions is None
            else max_drilldown_dimensions
        )
        if resolved_max_dims < 1:
            raise ValueError("max_drilldown_dimensions must be >= 1.")
        self.max_drilldown_dimensions: int = int(resolved_max_dims)

        if isinstance(statement_timeout_seconds, bool):
            raise ValueError("statement_timeout_seconds must be a positive finite number.")
        resolved_timeout = (
            float(config.investigation.statement_timeout_seconds)
            if statement_timeout_seconds is None
            else float(statement_timeout_seconds)
        )
        if not math.isfinite(resolved_timeout) or resolved_timeout <= 0:
            raise ValueError("statement_timeout_seconds must be > 0 and finite.")
        self.statement_timeout_seconds: float = resolved_timeout

        if max_workers < 1:
            raise ValueError("max_workers must be >= 1.")
        self.max_workers: int = int(max_workers)

    @staticmethod
    def _validate_allowlist(dimensions: Sequence[str]) -> FrozenSet[str]:
        validated: List[str] = []
        for dim in dimensions:
            if not isinstance(dim, str) or not _SAFE_IDENTIFIER_RE.match(dim):
                raise ValueError(f"Invalid allowlist dimension identifier: {dim!r}")
            validated.append(dim)
        if not validated:
            raise ValueError("allowed_dimensions cannot be empty.")
        return frozenset(validated)

    @staticmethod
    def _validate_min_sample_size(value: int) -> int:
        if not isinstance(value, int) or isinstance(value, bool):
            raise ValueError(f"min_sample_size must be an integer, got {value!r}")
        if value < _MIN_SUPPORT_FLOOR:
            raise ValueError(
                f"min_sample_size must be >= {_MIN_SUPPORT_FLOOR} to avoid noisy low-volume slices."
            )
        return value

    def validate_dimension(self, dimension: str) -> str:
        """Validates a dimension identifier against the strict allowlist."""
        if not isinstance(dimension, str) or not _SAFE_IDENTIFIER_RE.match(dimension):
            raise ValueError(
                f"Invalid dimension '{dimension}'. Allowed: {self.primary_dimensions}"
            )
        if dimension not in self.allowed_dimensions:
            raise ValueError(
                f"Unsupported dimension '{dimension}'. Allowed: {self.primary_dimensions}"
            )
        return dimension

    @staticmethod
    def validate_metric_id(metric_id: str) -> str:
        """Validates a metric_id against safe identifier characters."""
        if not isinstance(metric_id, str) or not _SAFE_METRIC_ID_RE.match(metric_id):
            raise ValueError(f"Invalid metric_id: {metric_id!r}")
        return metric_id

    @staticmethod
    def validate_timestamp(timestamp: str) -> str:
        """Validates and normalizes an ISO/SQL timestamp string."""
        if not isinstance(timestamp, str) or not timestamp.strip():
            raise ValueError(f"Invalid timestamp: {timestamp!r}")
        cleaned = timestamp.strip()
        if cleaned.endswith("Z"):
            cleaned = cleaned[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(cleaned)
        except ValueError as exc:
            raise ValueError(f"Invalid timestamp format: {timestamp!r}") from exc
        return parsed.strftime("%Y-%m-%d %H:%M:%S")

    def validate_filters(self, filters: Optional[Dict[str, str]]) -> Dict[str, str]:
        """Validates dimension filter keys against the allowlist and checks scalar values."""
        if not filters:
            return {}
        if not isinstance(filters, dict):
            raise ValueError("filters must be a mapping of dimension -> value.")
        validated: Dict[str, str] = {}
        for key, val in filters.items():
            safe_key = self.validate_dimension(key)
            if not isinstance(val, str) or not val or "\x00" in val or len(val) > 256:
                raise ValueError(f"Invalid filter value for '{safe_key}'.")
            validated[safe_key] = val
        return validated

    @staticmethod
    def _build_filter_clause(filters: Dict[str, str]) -> Tuple[str, List[str]]:
        if not filters:
            return "", []
        clauses: List[str] = []
        params: List[str] = []
        for dim_name, dim_val in sorted(filters.items()):
            clauses.append(
                "("
                "(dimension_1_name = ? AND dimension_1_value = ?) OR "
                "(dimension_2_name = ? AND dimension_2_value = ?) OR "
                "(dimension_3_name = ? AND dimension_3_value = ?)"
                ")"
            )
            params.extend([dim_name, dim_val, dim_name, dim_val, dim_name, dim_val])
        return " AND " + " AND ".join(clauses), params

    def _build_readonly_uri(self) -> str:
        raw = self.db_path
        if raw.startswith("file:"):
            parsed = urlparse(raw)
            query_params = dict(parse_qsl(parsed.query, keep_blank_values=True))
            mode = query_params.get("mode")
            if mode and mode != "ro":
                raise ValueError(f"Read-only mode required; got SQLite mode={mode!r}.")
            query_params["mode"] = "ro"
            return urlunparse(parsed._replace(query=urlencode(query_params)))

        resolved = Path(raw).resolve()
        if not resolved.exists():
            raise FileNotFoundError(f"Database file not found: {resolved}")
        return f"{resolved.as_uri()}?mode=ro"

    def open_readonly_connection(self) -> sqlite3.Connection:
        """Opens a thread-local SQLite connection enforced in read-only mode."""
        uri = self._build_readonly_uri()
        conn = sqlite3.connect(uri, uri=True, timeout=self.statement_timeout_seconds)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only = ON;")
        return conn

    def execute_readonly_query(
        self,
        query: str,
        params: Tuple[Any, ...] = (),
        conn: Optional[sqlite3.Connection] = None,
    ) -> List[sqlite3.Row]:
        """Executes a read-only parameterized SQL query with timeout enforcement."""
        stripped = query.lstrip().upper()
        if not (stripped.startswith("SELECT") or stripped.startswith("WITH")):
            raise ValueError("Only SELECT/WITH read-only queries are permitted.")

        owns_conn = conn is None
        active_conn = self.open_readonly_connection() if owns_conn else conn
        deadline = time.monotonic() + self.statement_timeout_seconds
        timed_out = False

        def _progress_check() -> int:
            nonlocal timed_out
            if time.monotonic() > deadline:
                timed_out = True
                return 1
            return 0

        try:
            if not owns_conn:
                active_conn.execute("PRAGMA query_only = ON;")
            active_conn.set_progress_handler(_progress_check, _PROGRESS_HANDLER_STEPS)
            cursor = active_conn.execute(query, params)
            return cursor.fetchall()
        except sqlite3.OperationalError as exc:
            if timed_out:
                raise QueryTimeoutError(
                    f"SQL query exceeded statement_timeout_seconds={self.statement_timeout_seconds}"
                ) from exc
            raise
        finally:
            active_conn.set_progress_handler(None, 0)
            if owns_conn:
                active_conn.close()

    def generate_slicing_query(
        self,
        metric_id: str,
        dimension: str,
        time_window: str,
        min_sample_size: Optional[int] = None,
        limit: int = 100,
        filters: Optional[Dict[str, str]] = None,
    ) -> Tuple[str, Tuple[Any, ...]]:
        """Builds a parameterized read-only dimensional aggregation query on kpi_raw_events."""
        safe_metric = self.validate_metric_id(metric_id)
        safe_dim = self.validate_dimension(dimension)
        safe_time = self.validate_timestamp(time_window)
        safe_filters = self.validate_filters(filters)
        support_floor = (
            self.min_sample_size
            if min_sample_size is None
            else self._validate_min_sample_size(min_sample_size)
        )
        if limit < 1:
            raise ValueError("limit must be >= 1.")

        filter_sql, filter_params = self._build_filter_clause(safe_filters)

        query = f"""
        SELECT
            CASE
                WHEN dimension_1_name = ? THEN dimension_1_value
                WHEN dimension_2_name = ? THEN dimension_2_value
                WHEN dimension_3_name = ? THEN dimension_3_value
            END AS dimension_value,
            COALESCE(SUM(volume), 0) AS volume,
            SUM(kpi_value) AS actual_kpi
        FROM kpi_raw_events
        WHERE metric_id = ?
          AND timestamp >= ?
          AND (dimension_1_name = ? OR dimension_2_name = ? OR dimension_3_name = ?)
          AND CASE
                WHEN dimension_1_name = ? THEN dimension_1_value
                WHEN dimension_2_name = ? THEN dimension_2_value
                WHEN dimension_3_name = ? THEN dimension_3_value
              END IS NOT NULL
          {filter_sql}
        GROUP BY dimension_value
        HAVING COALESCE(SUM(volume), 0) >= ?
        ORDER BY volume DESC
        LIMIT ?;
        """
        params: Tuple[Any, ...] = (
            safe_dim,
            safe_dim,
            safe_dim,
            safe_metric,
            safe_time,
            safe_dim,
            safe_dim,
            safe_dim,
            safe_dim,
            safe_dim,
            safe_dim,
            *filter_params,
            support_floor,
            int(limit),
        )
        return query, params

    def localize_temporal_window(
        self,
        metric_id: str,
        incident_timestamp: str,
        lookback_hours: int = 24,
        lookahead_hours: int = 0,
        limit: int = 500,
    ) -> TemporalLocalizationResult:
        """Stage 1: Localizes temporal deviation and residual magnitude on kpi_stream."""
        safe_metric = self.validate_metric_id(metric_id)
        safe_ts = self.validate_timestamp(incident_timestamp)
        if lookback_hours < 0 or lookahead_hours < 0:
            raise ValueError("lookback_hours and lookahead_hours must be >= 0.")
        if limit < 1:
            raise ValueError("limit must be >= 1.")

        incident_dt = datetime.strptime(safe_ts, "%Y-%m-%d %H:%M:%S")
        window_start = (incident_dt - timedelta(hours=lookback_hours)).strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        window_end = (incident_dt + timedelta(hours=lookahead_hours)).strftime(
            "%Y-%m-%d %H:%M:%S"
        )

        query = """
        SELECT
            strftime('%Y-%m-%d %H:00:00', timestamp) AS time_bucket,
            COALESCE(SUM(volume), 0) AS total_volume,
            AVG(kpi_value) AS actual_kpi,
            AVG(kpi_value * kpi_value) AS avg_sq_kpi,
            COUNT(*) AS sample_count
        FROM kpi_stream
        WHERE metric_id = ?
          AND timestamp >= ?
          AND timestamp <= ?
        GROUP BY time_bucket
        ORDER BY time_bucket DESC
        LIMIT ?;
        """
        rows = self.execute_readonly_query(
            query, (safe_metric, window_start, window_end, int(limit))
        )

        buckets: List[TemporalBucket] = []
        for row in rows:
            avg_kpi = float(row["actual_kpi"])
            avg_sq = float(row["avg_sq_kpi"])
            variance = max(0.0, avg_sq - (avg_kpi * avg_kpi))
            buckets.append(
                TemporalBucket(
                    time_bucket=str(row["time_bucket"]),
                    total_volume=int(row["total_volume"]),
                    actual_kpi=avg_kpi,
                    kpi_stddev=math.sqrt(variance),
                    sample_count=int(row["sample_count"]),
                )
            )

        target_bucket = incident_dt.strftime("%Y-%m-%d %H:00:00")
        incident_row = next((b for b in buckets if b.time_bucket == target_bucket), None)
        incident_kpi = incident_row.actual_kpi if incident_row else None
        incident_volume = incident_row.total_volume if incident_row else 0

        baseline_buckets = [b for b in buckets if b.time_bucket != target_bucket]
        if not baseline_buckets:
            baseline_buckets = buckets

        if baseline_buckets:
            vals = [b.actual_kpi for b in baseline_buckets]
            baseline_mean = sum(vals) / len(vals)
            var = sum((v - baseline_mean) ** 2 for v in vals) / len(vals)
            baseline_stddev = math.sqrt(var)
        else:
            baseline_mean = 0.0
            baseline_stddev = 0.0

        peak_ts: Optional[str] = None
        peak_z = 0.0
        for bucket in buckets:
            if baseline_stddev > 0:
                z = abs(bucket.actual_kpi - baseline_mean) / baseline_stddev
            else:
                z = 0.0
            if peak_ts is None or z > peak_z:
                peak_ts = bucket.time_bucket
                peak_z = z

        return TemporalLocalizationResult(
            metric_id=safe_metric,
            incident_timestamp=safe_ts,
            window_start=window_start,
            window_end=window_end,
            buckets=buckets,
            baseline_mean=baseline_mean,
            baseline_stddev=baseline_stddev,
            incident_kpi=incident_kpi,
            incident_volume=incident_volume,
            peak_deviation_timestamp=peak_ts,
            peak_z_score=peak_z,
        )

    def _build_attribution_query(
        self,
        metric_id: str,
        dimension: str,
        baseline_start: str,
        incident_start: str,
        incident_end: str,
        min_sample_size: int,
        limit: int,
        filters: Dict[str, str],
    ) -> Tuple[str, Tuple[Any, ...]]:
        filter_sql, filter_params = self._build_filter_clause(filters)

        # Aggregate raw events to hourly (bucket, dimension_value) sums first so slice
        # totals match kpi_stream's SUM(kpi_value) / SUM(volume) aggregation grain.
        query = f"""
        WITH hourly_slices AS (
            SELECT
                strftime('%Y-%m-%d %H:00:00', timestamp) AS time_bucket,
                CASE
                    WHEN dimension_1_name = ? THEN dimension_1_value
                    WHEN dimension_2_name = ? THEN dimension_2_value
                    WHEN dimension_3_name = ? THEN dimension_3_value
                END AS dimension_value,
                SUM(kpi_value) AS hourly_kpi,
                COALESCE(SUM(volume), 0) AS hourly_volume
            FROM kpi_raw_events
            WHERE metric_id = ?
              AND timestamp >= ?
              AND timestamp <= ?
              AND (dimension_1_name = ? OR dimension_2_name = ? OR dimension_3_name = ?)
              AND CASE
                    WHEN dimension_1_name = ? THEN dimension_1_value
                    WHEN dimension_2_name = ? THEN dimension_2_value
                    WHEN dimension_3_name = ? THEN dimension_3_value
                  END IS NOT NULL
              {filter_sql}
            GROUP BY time_bucket, dimension_value
        ),
        same_hour_baseline AS (
            SELECT
                dimension_value,
                AVG(hourly_kpi) AS expected_kpi
            FROM hourly_slices
            WHERE time_bucket < strftime('%Y-%m-%d %H:00:00', ?)
              AND strftime('%H', time_bucket) = strftime('%H', ?)
            GROUP BY dimension_value
        ),
        overall_baseline AS (
            SELECT
                dimension_value,
                AVG(hourly_kpi) AS expected_kpi
            FROM hourly_slices
            WHERE time_bucket < strftime('%Y-%m-%d %H:00:00', ?)
            GROUP BY dimension_value
        ),
        current_stats AS (
            SELECT
                dimension_value,
                AVG(hourly_kpi) AS actual_kpi,
                COALESCE(SUM(hourly_volume), 0) AS volume
            FROM hourly_slices
            WHERE time_bucket >= strftime('%Y-%m-%d %H:00:00', ?)
              AND time_bucket <= strftime('%Y-%m-%d %H:00:00', ?)
            GROUP BY dimension_value
            HAVING COALESCE(SUM(hourly_volume), 0) >= ?
        )
        SELECT
            c.dimension_value,
            COALESCE(sh.expected_kpi, ob.expected_kpi, c.actual_kpi) AS expected_kpi,
            c.actual_kpi,
            (c.actual_kpi - COALESCE(sh.expected_kpi, ob.expected_kpi, c.actual_kpi)) AS delta,
            c.volume,
            ABS(c.actual_kpi - COALESCE(sh.expected_kpi, ob.expected_kpi, c.actual_kpi)) * c.volume AS raw_weighted_impact
        FROM current_stats c
        LEFT JOIN same_hour_baseline sh ON c.dimension_value = sh.dimension_value
        LEFT JOIN overall_baseline ob ON c.dimension_value = ob.dimension_value
        ORDER BY raw_weighted_impact DESC, c.volume DESC, c.dimension_value ASC
        LIMIT ?;
        """

        params: Tuple[Any, ...] = (
            # hourly_slices
            dimension,
            dimension,
            dimension,
            metric_id,
            baseline_start,
            incident_end,
            dimension,
            dimension,
            dimension,
            dimension,
            dimension,
            dimension,
            *filter_params,
            # same_hour_baseline
            incident_start,
            incident_start,
            # overall_baseline
            incident_start,
            # current_stats
            incident_start,
            incident_end,
            min_sample_size,
            # outer limit
            int(limit),
        )
        return query, params

    @staticmethod
    def _normalize_scores(slices: List[DimensionVarianceSlice]) -> List[DimensionVarianceSlice]:
        if not slices:
            return []
        raw_impacts = [abs(s.delta) * s.volume for s in slices]
        total_impact = sum(raw_impacts)
        normalized: List[DimensionVarianceSlice] = []
        for s, impact in zip(slices, raw_impacts):
            score = (impact / total_impact) if total_impact > 0 else 0.0
            normalized.append(
                DimensionVarianceSlice(
                    dimension_name=s.dimension_name,
                    dimension_value=s.dimension_value,
                    expected_kpi=s.expected_kpi,
                    actual_kpi=s.actual_kpi,
                    delta=s.delta,
                    volume=s.volume,
                    variance_contribution_score=score,
                )
            )
        normalized.sort(
            key=lambda s: (
                -s.variance_contribution_score,
                -(abs(s.delta) * s.volume),
                -s.volume,
                s.dimension_name,
                s.dimension_value,
            )
        )
        return normalized

    def slice_dimension(
        self,
        metric_id: str,
        dimension: str,
        incident_start: str,
        incident_end: Optional[str] = None,
        baseline_lookback_hours: int = 168,
        min_sample_size: Optional[int] = None,
        limit: int = 50,
        filters: Optional[Dict[str, str]] = None,
    ) -> List[DimensionVarianceSlice]:
        """Executes a single thread-safe, read-only dimensional slice query."""
        safe_metric = self.validate_metric_id(metric_id)
        safe_dim = self.validate_dimension(dimension)
        safe_start = self.validate_timestamp(incident_start)
        safe_end = (
            safe_start
            if incident_end is None
            else self.validate_timestamp(incident_end)
        )
        if baseline_lookback_hours < 1:
            raise ValueError("baseline_lookback_hours must be >= 1.")
        if limit < 1:
            raise ValueError("limit must be >= 1.")

        support_floor = (
            self.min_sample_size
            if min_sample_size is None
            else self._validate_min_sample_size(min_sample_size)
        )
        safe_filters = self.validate_filters(filters)

        start_dt = datetime.strptime(safe_start, "%Y-%m-%d %H:%M:%S")
        baseline_start = (start_dt - timedelta(hours=baseline_lookback_hours)).strftime(
            "%Y-%m-%d %H:%M:%S"
        )

        query, params = self._build_attribution_query(
            metric_id=safe_metric,
            dimension=safe_dim,
            baseline_start=baseline_start,
            incident_start=safe_start,
            incident_end=safe_end,
            min_sample_size=support_floor,
            limit=limit,
            filters=safe_filters,
        )

        # Open a dedicated read-only connection per call for thread safety.
        rows = self.execute_readonly_query(query, params)
        raw_slices = [
            DimensionVarianceSlice(
                dimension_name=safe_dim,
                dimension_value=str(row["dimension_value"]),
                expected_kpi=float(row["expected_kpi"]),
                actual_kpi=float(row["actual_kpi"]),
                delta=float(row["delta"]),
                volume=int(row["volume"]),
                variance_contribution_score=0.0,
            )
            for row in rows
        ]
        return self._normalize_scores(raw_slices)

    def investigate(
        self,
        metric_id: str,
        incident_timestamp: str,
        dimensions: Optional[Sequence[str]] = None,
        incident_window_hours: int = 1,
        baseline_lookback_hours: int = 168,
        min_sample_size: Optional[int] = None,
        top_k: int = 10,
        filters: Optional[Dict[str, str]] = None,
    ) -> List[DimensionVarianceSlice]:
        """Stage 2: Runs parallel dimensional slicing across allowlisted dimensions and ranks root causes."""
        safe_metric = self.validate_metric_id(metric_id)
        safe_ts = self.validate_timestamp(incident_timestamp)
        if incident_window_hours < 1:
            raise ValueError("incident_window_hours must be >= 1.")
        if top_k < 1:
            raise ValueError("top_k must be >= 1.")

        support_floor = (
            self.min_sample_size
            if min_sample_size is None
            else self._validate_min_sample_size(min_sample_size)
        )
        safe_filters = self.validate_filters(filters)

        requested_dims = (
            list(dimensions) if dimensions is not None else list(self.primary_dimensions)
        )
        if not requested_dims:
            raise ValueError("At least one dimension must be provided for investigation.")

        validated_dims: List[str] = []
        for dim in requested_dims:
            safe_dim = self.validate_dimension(dim)
            if safe_dim not in validated_dims:
                validated_dims.append(safe_dim)
        pruned_dims = validated_dims[: self.max_drilldown_dimensions]

        end_dt = datetime.strptime(safe_ts, "%Y-%m-%d %H:%M:%S")
        start_dt = end_dt - timedelta(hours=incident_window_hours - 1)
        incident_start = start_dt.strftime("%Y-%m-%d %H:%M:%S")
        incident_end = end_dt.strftime("%Y-%m-%d %H:%M:%S")

        all_slices: List[DimensionVarianceSlice] = []
        worker_count = min(len(pruned_dims), self.max_workers)
        with ThreadPoolExecutor(max_workers=worker_count) as executor:
            futures = {
                executor.submit(
                    self.slice_dimension,
                    safe_metric,
                    dim,
                    incident_start,
                    incident_end,
                    baseline_lookback_hours,
                    support_floor,
                    max(top_k, 50),
                    safe_filters,
                ): dim
                for dim in pruned_dims
            }
            for future in as_completed(futures):
                all_slices.extend(future.result())

        ranked = self._normalize_scores(all_slices)
        return ranked[:top_k]

    def investigate_with_localization(
        self,
        metric_id: str,
        incident_timestamp: str,
        dimensions: Optional[Sequence[str]] = None,
        lookback_hours: int = 24,
        incident_window_hours: int = 1,
        baseline_lookback_hours: int = 168,
        min_sample_size: Optional[int] = None,
        top_k: int = 10,
        filters: Optional[Dict[str, str]] = None,
    ) -> InvestigationResult:
        """Runs Stage 1 temporal localization followed by Stage 2 parallel dimensional slicing."""
        localization = self.localize_temporal_window(
            metric_id=metric_id,
            incident_timestamp=incident_timestamp,
            lookback_hours=lookback_hours,
        )
        slices = self.investigate(
            metric_id=metric_id,
            incident_timestamp=incident_timestamp,
            dimensions=dimensions,
            incident_window_hours=incident_window_hours,
            baseline_lookback_hours=baseline_lookback_hours,
            min_sample_size=min_sample_size,
            top_k=top_k,
            filters=filters,
        )
        return InvestigationResult(localization=localization, slices=slices)
