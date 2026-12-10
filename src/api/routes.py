"""FastAPI route definitions for KPI Anomaly Investigator."""
from __future__ import annotations

from dataclasses import asdict, is_dataclass
import hmac
import math
import os
from pathlib import Path
import threading
import time
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse
import pandas as pd

from ..detection import AnomalyDetector
from ..investigation import DrillDownEngine
from ..orchestration import IncidentCoordinator
from ..reporting import PostMortemGenerator
from .cache import HybridCache
from .schemas import (
    AnomalyItem,
    CacheInvalidateResponse,
    DimensionSliceItem,
    HealthResponse,
    InvestigateRequest,
    InvestigationApiResponse,
    MetricSummary,
    TimeSeriesPoint,
)

_INVESTIGATION_LOCKS_GUARD = threading.Lock()
_INVESTIGATION_LOCKS: Dict[str, threading.Lock] = {}


def _get_metric_lock(metric_id: str) -> threading.Lock:
    with _INVESTIGATION_LOCKS_GUARD:
        lock = _INVESTIGATION_LOCKS.get(metric_id)
        if lock is None:
            lock = threading.Lock()
            _INVESTIGATION_LOCKS[metric_id] = lock
        return lock


_ARTIFACT_MAP: Dict[str, tuple[str, str]] = {
    "md": ("{slug}.md", "text/markdown; charset=utf-8"),
    "html": ("{slug}.html", "text/html; charset=utf-8"),
    "pdf": ("{slug}.pdf", "application/pdf"),
    "timeseries": ("{slug}_timeseries.png", "image/png"),
    "pareto": ("{slug}_pareto.png", "image/png"),
    "audit": ("{slug}_audit.json", "application/json"),
}

_LIST_METRICS_SQL = """
SELECT
    s.metric_id,
    MAX(s.metric_name) AS metric_name,
    MAX(s.domain) AS domain,
    COUNT(*) AS observations,
    MIN(s.timestamp) AS min_timestamp,
    MAX(s.timestamp) AS max_timestamp,
    COALESCE(SUM(s.volume), 0) AS total_volume,
    (
        SELECT s2.kpi_value
        FROM kpi_stream s2
        WHERE s2.metric_id = s.metric_id
        ORDER BY s2.timestamp DESC
        LIMIT 1
    ) AS latest_value
FROM kpi_stream s
GROUP BY s.metric_id
ORDER BY s.metric_id ASC;
""".strip()

_SERIES_SQL = """
SELECT timestamp, metric_id, metric_name, domain, kpi_value, volume
FROM kpi_stream
WHERE metric_id = ?
ORDER BY timestamp ASC;
""".strip()

router = APIRouter(prefix="/api", tags=["kpi"])


def _get_cache(request: Request) -> HybridCache:
    return request.app.state.cache


def _get_db_path(request: Request) -> str:
    return str(request.app.state.db_path)


def _get_reports_dir(request: Request) -> Path:
    return Path(request.app.state.reports_dir)


def _require_auth(authorization: Optional[str] = Header(default=None)) -> None:
    """Enforces constant-time Bearer token auth when API_AUTH_TOKEN is configured."""
    expected = os.getenv("API_AUTH_TOKEN", "").strip()
    if not expected:
        return
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid authorization header.")
    token = authorization[len("Bearer ") :].strip()
    if not hmac.compare_digest(token, expected):
        raise HTTPException(status_code=403, detail="Invalid authorization token.")


def _validate_metric_id(metric_id: str) -> str:
    try:
        return DrillDownEngine.validate_metric_id(metric_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Invalid metric_id format.") from exc


def _safe_float(value: Any, default: Optional[float] = None) -> Optional[float]:
    if value is None:
        return default
    try:
        num = float(value)
        return num if math.isfinite(num) else default
    except (TypeError, ValueError):
        return default


def _build_time_series(
    db_path: str,
    metric_id: str,
    z_threshold: float,
    seasonal: str,
    min_sample_size: int,
) -> tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    engine = DrillDownEngine(db_path=db_path)
    rows = engine.execute_readonly_query(_SERIES_SQL, (metric_id,))
    if not rows:
        return [], []

    df = pd.DataFrame([dict(r) for r in rows])
    series = pd.to_numeric(df["kpi_value"], errors="coerce")
    volumes = pd.to_numeric(df["volume"], errors="coerce")
    detector = AnomalyDetector(
        z_threshold=z_threshold,
        seasonal=seasonal,
        min_sample_size=min_sample_size,
    )
    det_df = detector.fit_and_detect(series, volumes=volumes)
    events = detector.extract_events(
        det_df,
        metric_name=metric_id,
        timestamps=df["timestamp"],
        only_anomalies=True,
    )

    points: List[Dict[str, Any]] = []
    for idx_pos in range(len(df)):
        raw_row = df.iloc[idx_pos]
        det_row = det_df.iloc[idx_pos]
        is_anom = bool(det_row["is_anomaly"])
        vol_num = _safe_float(volumes.iloc[idx_pos], 0.0)
        safe_vol = int(vol_num) if vol_num is not None and vol_num >= 0 else 0
        points.append(
            {
                "timestamp": str(raw_row["timestamp"]),
                "kpi_value": float(_safe_float(det_row["actual"], 0.0) or 0.0),
                "volume": safe_vol,
                "expected_value": _safe_float(det_row.get("expected")),
                "upper_band": _safe_float(det_row.get("upper_bound")),
                "lower_band": _safe_float(det_row.get("lower_bound")),
                "z_score": _safe_float(det_row.get("z_score")),
                "is_anomaly": is_anom,
                "severity": str(det_row.get("severity", "NONE")) if is_anom else "NONE",
            }
        )
    return points, [asdict(ev) for ev in events]


@router.get("/health", response_model=HealthResponse)
def health(
    cache: HybridCache = Depends(_get_cache),
) -> HealthResponse:
    stats = cache.stats()
    return HealthResponse(
        status="ok",
        cache_backend=stats["backend"],
        redis_connected=stats["redis_connected"],
        cache_ttl_seconds=stats["ttl_seconds"],
        cached_keys=stats["cached_keys"],
    )


@router.get("/metrics", response_model=List[MetricSummary])
def list_metrics(
    refresh: bool = Query(default=False),
    cache: HybridCache = Depends(_get_cache),
    db_path: str = Depends(_get_db_path),
) -> List[MetricSummary]:
    cache_key = "metrics:list"
    if not refresh:
        lookup = cache.get(cache_key)
        if lookup.hit and isinstance(lookup.value, list):
            return [MetricSummary(**item) for item in lookup.value]

    engine = DrillDownEngine(db_path=db_path)
    rows = engine.execute_readonly_query(_LIST_METRICS_SQL)
    summaries = [
        {
            "metric_id": str(r["metric_id"]),
            "metric_name": str(r["metric_name"] or r["metric_id"]),
            "domain": str(r["domain"] or "unknown"),
            "observations": int(r["observations"]),
            "min_timestamp": str(r["min_timestamp"]),
            "max_timestamp": str(r["max_timestamp"]),
            "latest_value": float(_safe_float(r["latest_value"], 0.0) or 0.0),
            "total_volume": int(r["total_volume"] or 0),
        }
        for r in rows
    ]
    cache.set(cache_key, summaries)
    return [MetricSummary(**item) for item in summaries]


def _run_or_get_investigation(
    metric_id: str,
    req: InvestigateRequest,
    cache: HybridCache,
    db_path: str,
    reports_dir: Path,
) -> InvestigationApiResponse:
    _validate_metric_id(metric_id)
    cache_key = (
        f"investigate:{metric_id}:z={repr(float(req.z_threshold))}:"
        f"s={req.seasonal}:m={req.min_sample_size}:k={req.top_k}"
    )

    if not req.refresh:
        lookup = cache.get(cache_key)
        if lookup.hit and isinstance(lookup.value, dict):
            payload = dict(lookup.value)
            payload["cache_hit"] = True
            payload["cache_backend"] = lookup.backend
            payload["cache_ttl_remaining"] = lookup.ttl_remaining
            return InvestigationApiResponse(**payload)

    started = time.perf_counter()
    detector = AnomalyDetector(
        z_threshold=req.z_threshold,
        seasonal=req.seasonal,
        min_sample_size=req.min_sample_size,
    )
    coordinator = IncidentCoordinator(
        db_path=db_path,
        output_dir=reports_dir,
        detector=detector,
    )

    try:
        with _get_metric_lock(metric_id):
            result = coordinator.investigate_metric(
                metric_id=metric_id,
                output_dir=reports_dir,
                z_threshold=req.z_threshold,
                seasonal=req.seasonal,
                min_sample_size=req.min_sample_size,
                top_k=req.top_k,
            )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Metric not found or insufficient data.") from exc

    time_series, anomalies = _build_time_series(
        db_path=db_path,
        metric_id=metric_id,
        z_threshold=req.z_threshold,
        seasonal=req.seasonal,
        min_sample_size=req.min_sample_size,
    )

    slug = result.get("slug")
    artifact_urls: Dict[str, str] = {}
    if isinstance(slug, str) and slug:
        raw_artifacts = result.get("artifacts", {})
        url_key_map = {
            "markdown": "md",
            "html": "html",
            "pdf": "pdf",
            "timeseries_chart": "timeseries",
            "pareto_chart": "pareto",
            "audit_log": "audit",
        }
        for src_key, api_key in url_key_map.items():
            if src_key in raw_artifacts:
                artifact_urls[api_key] = f"/api/reports/{slug}/{api_key}"

    duration = round(time.perf_counter() - started, 4)
    payload: Dict[str, Any] = {
        "status": str(result["status"]),
        "metric_id": str(result["metric_id"]),
        "metric_name": str(result["metric_name"]),
        "domain": str(result["domain"]),
        "slug": slug,
        "observations": int(result["observations"]),
        "anomaly_count": int(result["anomaly_count"]),
        "z_threshold": float(req.z_threshold),
        "seasonal": req.seasonal,
        "dimensions": list(result.get("dimensions", [])),
        "peak_event": (
            asdict(result["peak_event"])
            if is_dataclass(result.get("peak_event"))
            else result.get("peak_event")
        ),
        "anomalies": anomalies,
        "slices": [
            asdict(s) if is_dataclass(s) else s
            for s in result.get("slices", [])
        ],
        "time_series": time_series,
        "artifacts": artifact_urls,
        "duration_seconds": duration,
        "cache_hit": False,
        "cache_backend": "memory",
        "cache_ttl_remaining": cache.ttl_seconds,
    }
    response_model = InvestigationApiResponse(**payload)
    serialized = response_model.model_dump()
    backend = cache.set(cache_key, serialized)
    serialized["cache_backend"] = backend
    return InvestigationApiResponse(**serialized)


@router.get("/metrics/{metric_id}/investigate", response_model=InvestigationApiResponse)
def get_investigation(
    metric_id: str,
    z_threshold: float = Query(default=2.5, gt=0.0, le=20.0),
    seasonal: Literal["add", "mul"] = Query(default="add"),
    min_sample_size: int = Query(default=100, ge=100, le=100000),
    top_k: int = Query(default=10, ge=1, le=50),
    refresh: bool = Query(default=False),
    cache: HybridCache = Depends(_get_cache),
    db_path: str = Depends(_get_db_path),
    reports_dir: Path = Depends(_get_reports_dir),
) -> InvestigationApiResponse:
    req = InvestigateRequest(
        z_threshold=z_threshold,
        seasonal=seasonal,
        min_sample_size=min_sample_size,
        top_k=top_k,
        refresh=refresh,
    )
    return _run_or_get_investigation(metric_id, req, cache, db_path, reports_dir)


@router.post("/metrics/{metric_id}/investigate", response_model=InvestigationApiResponse)
def post_investigation(
    metric_id: str,
    req: InvestigateRequest,
    cache: HybridCache = Depends(_get_cache),
    db_path: str = Depends(_get_db_path),
    reports_dir: Path = Depends(_get_reports_dir),
) -> InvestigationApiResponse:
    return _run_or_get_investigation(metric_id, req, cache, db_path, reports_dir)


@router.post("/cache/invalidate", response_model=CacheInvalidateResponse, dependencies=[Depends(_require_auth)])
def invalidate_cache(
    prefix: str = Query(default=""),
    cache: HybridCache = Depends(_get_cache),
) -> CacheInvalidateResponse:
    res = cache.invalidate_prefix(prefix)
    return CacheInvalidateResponse(
        status="invalidated",
        backend=res["backend"],
        deleted=int(res["deleted"]),
    )


@router.get("/reports/{slug}/{artifact}")
def download_report_artifact(
    slug: str,
    artifact: str,
    reports_dir: Path = Depends(_get_reports_dir),
) -> FileResponse:
    if artifact not in _ARTIFACT_MAP:
        raise HTTPException(status_code=404, detail="Unsupported report artifact.")
    try:
        safe_slug = PostMortemGenerator.sanitize_slug(slug)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    template, media_type = _ARTIFACT_MAP[artifact]
    filename = template.format(slug=safe_slug)
    base = reports_dir.resolve()
    target = (base / filename).resolve()
    if target.parent != base or not target.is_file():
        raise HTTPException(status_code=404, detail="Report artifact not found.")

    return FileResponse(path=target, media_type=media_type, filename=filename)
