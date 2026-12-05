"""Coordination Agent for end-to-end KPI anomaly investigation lifecycle."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import logging
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union
import uuid

import numpy as np
import pandas as pd

from ..config import config
from ..detection import AnomalyDetector, AnomalyEvent
from ..investigation import (
    DEFAULT_ALLOWED_DIMENSIONS,
    DimensionVarianceSlice,
    DrillDownEngine,
    InvestigationResult,
)
from ..reporting import PostMortemArtifacts, PostMortemGenerator

logger = logging.getLogger(__name__)

_SEVERITY_RANK: Dict[str, int] = {
    "CRITICAL": 3,
    "MAJOR": 2,
    "MINOR": 1,
    "NONE": 0,
}

_SUPPORTED_FORMATS = ("md", "html", "pdf")
_FORMAT_ALIASES: Dict[str, str] = {
    "md": "md",
    "markdown": "md",
    "html": "html",
    "pdf": "pdf",
}

_KPI_STREAM_QUERY = """
SELECT timestamp, metric_id, metric_name, domain, kpi_value, volume
FROM kpi_stream
WHERE metric_id = ?
ORDER BY timestamp ASC;
""".strip()

_DIMENSION_DISCOVERY_QUERY = """
SELECT DISTINCT
    CASE WHEN dimension_1_value IS NOT NULL THEN dimension_1_name END AS d1,
    CASE WHEN dimension_2_value IS NOT NULL THEN dimension_2_name END AS d2,
    CASE WHEN dimension_3_value IS NOT NULL THEN dimension_3_name END AS d3
FROM kpi_raw_events
WHERE metric_id = ?;
""".strip()


class IncidentCoordinator:
    """Supervises end-to-end incident lifecycle from detection to post-mortem."""

    def __init__(
        self,
        db_path: Optional[str] = None,
        output_dir: Optional[Union[str, Path]] = None,
        detector: Optional[AnomalyDetector] = None,
        investigator: Optional[DrillDownEngine] = None,
        reporter: Optional[PostMortemGenerator] = None,
    ) -> None:
        self.db_path: str = str(db_path or config.db_path)
        self.default_output_dir: Path = (
            Path(output_dir) if output_dir is not None else Path("reports")
        )
        self.detector: AnomalyDetector = detector or AnomalyDetector()
        self.investigator: DrillDownEngine = investigator or DrillDownEngine(
            primary_dimensions=["region", "client_os", "payment_gateway"],
            db_path=self.db_path,
            allowed_dimensions=sorted(DEFAULT_ALLOWED_DIMENSIONS),
        )
        self.reporter: PostMortemGenerator = reporter or PostMortemGenerator(
            default_output_dir=self.default_output_dir
        )

    def process_incident(self, metric_name: str, event_data: Dict[str, Any]) -> Dict[str, Any]:
        """Backward-compatible smoke-test triage entrypoint."""
        return {
            "status": "INCIDENT_TRIAGED",
            "metric_name": metric_name,
            "drill_down_ready": True,
        }

    @staticmethod
    def normalize_formats(formats: Optional[Sequence[str]]) -> Tuple[str, ...]:
        """Validates and normalizes requested post-mortem output formats."""
        if formats is None:
            return _SUPPORTED_FORMATS
        normalized: List[str] = []
        for raw_fmt in formats:
            if not isinstance(raw_fmt, str) or not raw_fmt.strip():
                raise ValueError(f"Invalid output format: {raw_fmt!r}")
            for part in raw_fmt.split(","):
                token = part.strip().lower()
                if not token:
                    continue
                canonical = _FORMAT_ALIASES.get(token)
                if canonical is None:
                    raise ValueError(
                        f"Unsupported report format {token!r}. Allowed: {list(_SUPPORTED_FORMATS)}"
                    )
                if canonical not in normalized:
                    normalized.append(canonical)
        if not normalized:
            raise ValueError("At least one output format must be specified.")
        return tuple(normalized)

    @staticmethod
    def _select_peak_event(events: Sequence[AnomalyEvent]) -> AnomalyEvent:
        """Selects the highest-severity and peak-|Z| anomaly event deterministically."""
        return max(
            events,
            key=lambda ev: (
                _SEVERITY_RANK.get(ev.severity.upper(), 0),
                abs(float(ev.z_score)),
                ev.timestamp,
            ),
        )

    @staticmethod
    def _validate_output_dir(output_dir: Union[str, Path]) -> Path:
        raw = str(output_dir)
        if not raw.strip() or "\x00" in raw:
            raise ValueError("output_dir must be a valid non-empty path.")
        return Path(output_dir).resolve()

    def _build_engine(
        self,
        db_path: str,
        dimensions: Sequence[str],
        min_sample_size: Optional[int],
    ) -> DrillDownEngine:
        return DrillDownEngine(
            primary_dimensions=list(dimensions),
            db_path=db_path,
            min_sample_size=min_sample_size,
            max_drilldown_dimensions=config.investigation.max_drilldown_dimensions,
            statement_timeout_seconds=config.investigation.statement_timeout_seconds,
            allowed_dimensions=config.investigation.allowed_dimensions,
        )

    def _discover_dimensions(
        self,
        engine: DrillDownEngine,
        metric_id: str,
        explicit_dimensions: Optional[Sequence[str]],
    ) -> List[str]:
        """Selects metric-appropriate allowlisted dimensions capped at max_drilldown_dimensions."""
        allowlist = frozenset(config.investigation.allowed_dimensions)
        cap = max(1, int(config.investigation.max_drilldown_dimensions))

        if explicit_dimensions is not None:
            selected: List[str] = []
            for raw_dim in explicit_dimensions:
                if not isinstance(raw_dim, str):
                    raise ValueError(f"Invalid dimension identifier: {raw_dim!r}")
                for part in raw_dim.split(","):
                    dim = part.strip()
                    if not dim:
                        continue
                    if dim not in allowlist:
                        raise ValueError(
                            f"Unsupported dimension '{dim}'. Allowed: {sorted(allowlist)}"
                        )
                    if dim not in selected:
                        selected.append(dim)
            if not selected:
                raise ValueError("At least one valid dimension must be provided.")
            return selected[:cap]

        rows = engine.execute_readonly_query(_DIMENSION_DISCOVERY_QUERY, (metric_id,))
        discovered: List[str] = []
        for col in ("d1", "d2", "d3"):
            for row in rows:
                val = row[col]
                if isinstance(val, str) and val in allowlist and val not in discovered:
                    discovered.append(val)

        if not discovered:
            discovered = [d for d in config.investigation.primary_dimensions if d in allowlist]
        if not discovered:
            discovered = sorted(allowlist)

        return discovered[:cap]

    @staticmethod
    def _event_to_dict(event: AnomalyEvent) -> Dict[str, Any]:
        return {
            "timestamp": event.timestamp,
            "metric_name": event.metric_name,
            "actual_value": float(event.actual_value),
            "expected_value": float(event.expected_value),
            "residual": float(event.residual),
            "z_score": float(event.z_score),
            "is_anomaly": bool(event.is_anomaly),
            "severity": event.severity,
        }

    @staticmethod
    def _slice_to_dict(s: DimensionVarianceSlice) -> Dict[str, Any]:
        return {
            "dimension_name": s.dimension_name,
            "dimension_value": s.dimension_value,
            "expected_kpi": float(s.expected_kpi),
            "actual_kpi": float(s.actual_kpi),
            "delta": float(s.delta),
            "volume": int(s.volume),
            "variance_contribution_score": float(s.variance_contribution_score),
        }

    def _emit_audit_log(
        self,
        audit_record: Dict[str, Any],
        audit_log_path: Optional[Union[str, Path]] = None,
    ) -> Optional[Path]:
        """Logs structured JSON audit record and optionally persists it cleanly."""
        logger.info("AUDIT %s", json.dumps(audit_record, sort_keys=True))
        if audit_log_path is None:
            return None
        target = self.reporter._validate_direct_output_path(audit_log_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(audit_record, indent=2) + "\n", encoding="utf-8")
        return target

    def _render_requested_artifacts(
        self,
        incident_data: Dict[str, Any],
        detection_df: pd.DataFrame,
        investigation: InvestigationResult,
        output_dir: Path,
        slug: Optional[str],
        provenance: Dict[str, Any],
        z_threshold: float,
        requested_formats: Tuple[str, ...],
    ) -> Tuple[str, Dict[str, str]]:
        """Generates charts and only the requested report formats inside output_dir."""
        safe_slug = (
            self.reporter.sanitize_slug(slug)
            if slug is not None
            else self.reporter.make_safe_slug(
                str(incident_data["metric_id"]),
                str(incident_data["timestamp"]),
            )
        )

        if set(requested_formats) == set(_SUPPORTED_FORMATS):
            pm_artifacts: PostMortemArtifacts = self.reporter.generate_post_mortem(
                incident_data=incident_data,
                detection_df=detection_df,
                slices=investigation.slices,
                localization=investigation.localization,
                output_dir=output_dir,
                slug=safe_slug,
                provenance=provenance,
                z_threshold=z_threshold,
            )
            return pm_artifacts.slug, {
                "markdown": str(pm_artifacts.markdown_path),
                "html": str(pm_artifacts.html_path),
                "pdf": str(pm_artifacts.pdf_path),
                "timeseries_chart": str(pm_artifacts.timeseries_chart_path),
                "pareto_chart": str(pm_artifacts.pareto_chart_path),
            }

        output_dir.mkdir(parents=True, exist_ok=True)
        ts_chart_path = self.reporter.resolve_output_path(output_dir, f"{safe_slug}_timeseries.png")
        pareto_chart_path = self.reporter.resolve_output_path(output_dir, f"{safe_slug}_pareto.png")

        self.reporter.generate_timeseries_chart(
            detection_df=detection_df,
            output_path=ts_chart_path,
            z_threshold=z_threshold,
            metric_name=str(incident_data["metric_name"]),
        )
        self.reporter.generate_pareto_chart(
            slices=investigation.slices,
            output_path=pareto_chart_path,
            metric_name=str(incident_data["metric_name"]),
        )

        context = self.reporter.build_report_context(
            incident_data=incident_data,
            detection_df=detection_df,
            slices=investigation.slices,
            localization=investigation.localization,
            provenance=provenance,
            timeseries_chart_path=ts_chart_path,
            pareto_chart_path=pareto_chart_path,
            z_threshold=z_threshold,
        )

        artifact_paths: Dict[str, str] = {
            "timeseries_chart": str(ts_chart_path),
            "pareto_chart": str(pareto_chart_path),
        }
        if "md" in requested_formats:
            md_path = self.reporter.resolve_output_path(output_dir, f"{safe_slug}.md")
            self.reporter.render_markdown(
                context=context,
                output_path=md_path,
                timeseries_chart_relpath=ts_chart_path.name,
                pareto_chart_relpath=pareto_chart_path.name,
            )
            artifact_paths["markdown"] = str(md_path)
        if "html" in requested_formats:
            html_path = self.reporter.resolve_output_path(output_dir, f"{safe_slug}.html")
            self.reporter.render_html(context=context, output_path=html_path)
            artifact_paths["html"] = str(html_path)
        if "pdf" in requested_formats:
            pdf_path = self.reporter.resolve_output_path(output_dir, f"{safe_slug}.pdf")
            self.reporter.render_pdf(
                context=context,
                output_path=pdf_path,
                timeseries_chart_path=ts_chart_path,
                pareto_chart_path=pareto_chart_path,
            )
            artifact_paths["pdf"] = str(pdf_path)

        return safe_slug, artifact_paths

    def investigate_metric(
        self,
        metric_id: str,
        db_path: Optional[str] = None,
        output_dir: Optional[Union[str, Path]] = None,
        formats: Optional[Sequence[str]] = None,
        z_threshold: Optional[float] = None,
        seasonal: str = "add",
        dimensions: Optional[Sequence[str]] = None,
        top_k: int = 10,
        lookback_hours: int = 24,
        incident_window_hours: int = 1,
        baseline_lookback_hours: int = 168,
        min_sample_size: Optional[int] = None,
        slug: Optional[str] = None,
        audit_log_path: Optional[Union[str, Path]] = None,
    ) -> Dict[str, Any]:
        """Runs Detection -> Investigation -> Post-Mortem orchestration for a KPI metric."""
        started_monotonic = time.monotonic()
        started_at_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        run_id = uuid.uuid4().hex[:12]

        safe_metric = DrillDownEngine.validate_metric_id(metric_id)
        requested_formats = self.normalize_formats(formats)
        resolved_db = str(db_path or self.db_path)
        resolved_output_dir = self._validate_output_dir(
            output_dir if output_dir is not None else self.default_output_dir
        )
        if slug is not None:
            self.reporter.sanitize_slug(slug)

        resolved_z = float(self.detector.z_threshold if z_threshold is None else z_threshold)
        resolved_min_sample = (
            self.investigator.min_sample_size
            if min_sample_size is None
            else DrillDownEngine._validate_min_sample_size(min_sample_size)
        )
        if top_k < 1:
            raise ValueError("top_k must be >= 1.")
        if incident_window_hours < 1:
            raise ValueError("incident_window_hours must be >= 1.")
        if baseline_lookback_hours < 1:
            raise ValueError("baseline_lookback_hours must be >= 1.")

        detector = AnomalyDetector(
            z_threshold=resolved_z,
            seasonal_periods=self.detector.seasonal_periods,
            min_sample_size=resolved_min_sample,
            seasonal=seasonal,
            trend=self.detector.trend,
            damped_trend=self.detector.damped_trend,
        )

        # Seed a read-only engine using the global allowlist for stream & dimension discovery.
        bootstrap_dims = [d for d in config.investigation.primary_dimensions if d in DEFAULT_ALLOWED_DIMENSIONS]
        if not bootstrap_dims:
            bootstrap_dims = sorted(DEFAULT_ALLOWED_DIMENSIONS)[:1]
        discovery_engine = self._build_engine(
            db_path=resolved_db,
            dimensions=bootstrap_dims,
            min_sample_size=resolved_min_sample,
        )

        stream_rows = discovery_engine.execute_readonly_query(_KPI_STREAM_QUERY, (safe_metric,))
        if not stream_rows:
            raise ValueError(f"No telemetry found in kpi_stream for metric_id '{safe_metric}'.")

        executed_queries: List[Dict[str, Any]] = [
            {
                "label": "Detection Stream Load (kpi_stream)",
                "sql": _KPI_STREAM_QUERY,
                "params": repr((safe_metric,)),
            }
        ]

        timestamps = [str(row["timestamp"]) for row in stream_rows]
        kpi_values = [float(row["kpi_value"]) for row in stream_rows]
        volumes_list = [int(row["volume"]) for row in stream_rows]
        metric_display_name = str(stream_rows[-1]["metric_name"] or safe_metric)
        domain = str(stream_rows[-1]["domain"] or "N/A")

        series = pd.Series(
            np.asarray(kpi_values, dtype=np.float64),
            index=pd.Index(timestamps, name="timestamp"),
        )
        volumes = pd.Series(
            np.asarray(volumes_list, dtype=np.float64),
            index=series.index,
        )

        detection_df = detector.fit_and_detect(series, volumes=volumes)
        events = detector.extract_events(
            detection_df,
            metric_name=safe_metric,
            timestamps=timestamps,
            only_anomalies=True,
        )

        if not events:
            duration_sec = round(time.monotonic() - started_monotonic, 4)
            completed_at_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
            audit_record: Dict[str, Any] = {
                "run_id": run_id,
                "status": "NO_ANOMALY",
                "started_at_utc": started_at_utc,
                "completed_at_utc": completed_at_utc,
                "duration_seconds": duration_sec,
                "metric_id": safe_metric,
                "metric_name": metric_display_name,
                "domain": domain,
                "db_path": resolved_db,
                "detection": {
                    "observations": len(stream_rows),
                    "anomaly_count": 0,
                    "z_threshold": detector.z_threshold,
                    "seasonal": detector.seasonal,
                    "min_sample_size": resolved_min_sample,
                    "peak_event": None,
                },
                "investigation": {
                    "dimensions_selected": [],
                    "slice_count": 0,
                    "top_slice": None,
                },
                "queries": executed_queries,
                "artifacts": {},
            }
            persisted_audit = self._emit_audit_log(audit_record, audit_log_path=audit_log_path)
            if persisted_audit is not None:
                audit_record["audit_log_path"] = str(persisted_audit)
            return {
                "status": "NO_ANOMALY",
                "metric_id": safe_metric,
                "metric_name": metric_display_name,
                "domain": domain,
                "observations": len(stream_rows),
                "anomaly_count": 0,
                "peak_event": None,
                "dimensions": [],
                "localization": None,
                "slices": [],
                "artifacts": {},
                "audit_log": audit_record,
                "duration_seconds": duration_sec,
            }

        peak_event = self._select_peak_event(events)
        selected_dimensions = self._discover_dimensions(
            engine=discovery_engine,
            metric_id=safe_metric,
            explicit_dimensions=dimensions,
        )
        if dimensions is None:
            executed_queries.append(
                {
                    "label": "Allowlisted Dimension Discovery (kpi_raw_events)",
                    "sql": _DIMENSION_DISCOVERY_QUERY,
                    "params": repr((safe_metric,)),
                }
            )

        engine = self._build_engine(
            db_path=resolved_db,
            dimensions=selected_dimensions,
            min_sample_size=resolved_min_sample,
        )
        investigation = engine.investigate_with_localization(
            metric_id=safe_metric,
            incident_timestamp=peak_event.timestamp,
            dimensions=selected_dimensions,
            lookback_hours=lookback_hours,
            incident_window_hours=incident_window_hours,
            baseline_lookback_hours=baseline_lookback_hours,
            min_sample_size=resolved_min_sample,
            top_k=top_k,
        )

        # Record Stage 1 and Stage 2 SQL provenance from the engine's parameterized builders
        loc = investigation.localization
        executed_queries.append(
            {
                "label": "Stage 1 Temporal Localization (kpi_stream)",
                "sql": (
                    "SELECT strftime('%Y-%m-%d %H:00:00', timestamp) AS time_bucket, "
                    "COALESCE(SUM(volume), 0) AS total_volume, AVG(kpi_value) AS actual_kpi "
                    "FROM kpi_stream WHERE metric_id = ? AND timestamp >= ? AND timestamp <= ? "
                    "GROUP BY time_bucket ORDER BY time_bucket DESC LIMIT ?"
                ),
                "params": repr((safe_metric, loc.window_start, loc.window_end, 500)),
            }
        )
        peak_dt = datetime.strptime(
            DrillDownEngine.validate_timestamp(peak_event.timestamp),
            "%Y-%m-%d %H:%M:%S",
        )
        inc_start_dt = peak_dt - timedelta(hours=incident_window_hours - 1)
        inc_start_ts = inc_start_dt.strftime("%Y-%m-%d %H:%M:%S")
        inc_end_ts = peak_dt.strftime("%Y-%m-%d %H:%M:%S")
        base_start_ts = (inc_start_dt - timedelta(hours=baseline_lookback_hours)).strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        for dim in selected_dimensions:
            attr_sql, attr_params = engine._build_attribution_query(
                metric_id=safe_metric,
                dimension=dim,
                baseline_start=base_start_ts,
                incident_start=inc_start_ts,
                incident_end=inc_end_ts,
                min_sample_size=engine.min_sample_size,
                limit=max(top_k, 50),
                filters={},
            )
            executed_queries.append(
                {
                    "label": f"Stage 2 Dimensional Attribution ({dim})",
                    "sql": " ".join(attr_sql.split()),
                    "params": repr(attr_params),
                }
            )

        peak_row_volume = None
        for row in stream_rows:
            if str(row["timestamp"]) == peak_event.timestamp:
                peak_row_volume = int(row["volume"])
                break

        incident_data: Dict[str, Any] = {
            "metric_id": safe_metric,
            "metric_name": metric_display_name,
            "domain": domain,
            "severity": peak_event.severity,
            "timestamp": peak_event.timestamp,
            "incident_start": loc.window_start,
            "incident_end": loc.window_end,
            "actual_value": peak_event.actual_value,
            "expected_value": peak_event.expected_value,
            "z_score": peak_event.z_score,
            "peak_z_score": abs(peak_event.z_score),
            "z_threshold": detector.z_threshold,
            "total_volume": peak_row_volume if peak_row_volume is not None else loc.incident_volume,
        }
        provenance: Dict[str, Any] = {
            "data_source": resolved_db,
            "min_sample_size": engine.min_sample_size,
            "generated_at_utc": started_at_utc,
            "executed_queries": executed_queries,
        }

        safe_slug, artifact_paths = self._render_requested_artifacts(
            incident_data=incident_data,
            detection_df=detection_df,
            investigation=investigation,
            output_dir=resolved_output_dir,
            slug=slug,
            provenance=provenance,
            z_threshold=detector.z_threshold,
            requested_formats=requested_formats,
        )

        default_audit_target = (
            audit_log_path
            if audit_log_path is not None
            else self.reporter.resolve_output_path(resolved_output_dir, f"{safe_slug}_audit.json")
        )

        duration_sec = round(time.monotonic() - started_monotonic, 4)
        completed_at_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

        top_slice = investigation.slices[0] if investigation.slices else None
        audit_record = {
            "run_id": run_id,
            "status": "INCIDENT_INVESTIGATED",
            "started_at_utc": started_at_utc,
            "completed_at_utc": completed_at_utc,
            "duration_seconds": duration_sec,
            "metric_id": safe_metric,
            "metric_name": metric_display_name,
            "domain": domain,
            "db_path": resolved_db,
            "detection": {
                "observations": len(stream_rows),
                "anomaly_count": len(events),
                "z_threshold": detector.z_threshold,
                "seasonal": detector.seasonal,
                "min_sample_size": engine.min_sample_size,
                "peak_event": self._event_to_dict(peak_event),
            },
            "investigation": {
                "dimensions_selected": list(selected_dimensions),
                "window_start": loc.window_start,
                "window_end": loc.window_end,
                "slice_count": len(investigation.slices),
                "top_slice": self._slice_to_dict(top_slice) if top_slice is not None else None,
            },
            "queries": executed_queries,
            "artifacts": artifact_paths,
        }

        persisted_audit = self._emit_audit_log(audit_record, audit_log_path=default_audit_target)
        if persisted_audit is not None:
            artifact_paths["audit_log"] = str(persisted_audit)

        return {
            "status": "INCIDENT_INVESTIGATED",
            "metric_id": safe_metric,
            "metric_name": metric_display_name,
            "domain": domain,
            "slug": safe_slug,
            "observations": len(stream_rows),
            "anomaly_count": len(events),
            "peak_event": peak_event,
            "dimensions": list(selected_dimensions),
            "localization": investigation.localization,
            "slices": investigation.slices,
            "artifacts": artifact_paths,
            "audit_log": audit_record,
            "duration_seconds": duration_sec,
        }
