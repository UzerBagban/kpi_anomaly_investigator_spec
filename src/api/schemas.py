"""Pydantic schemas for the KPI Anomaly Investigator FastAPI backend."""
from __future__ import annotations

from typing import Dict, List, Literal, Optional
from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: str
    db_path: str
    cache_backend: str
    redis_connected: bool
    cache_ttl_seconds: int
    cached_keys: int


class MetricSummary(BaseModel):
    metric_id: str
    metric_name: str
    domain: str
    observations: int
    min_timestamp: str
    max_timestamp: str
    latest_value: float
    total_volume: int


class TimeSeriesPoint(BaseModel):
    timestamp: str
    kpi_value: float
    volume: int
    expected_value: Optional[float] = None
    upper_band: Optional[float] = None
    lower_band: Optional[float] = None
    z_score: Optional[float] = None
    is_anomaly: bool = False
    severity: str = "NONE"


class AnomalyItem(BaseModel):
    timestamp: str
    metric_name: str
    actual_value: float
    expected_value: float
    residual: float
    z_score: float
    is_anomaly: bool
    severity: str


class DimensionSliceItem(BaseModel):
    dimension_name: str
    dimension_value: str
    expected_kpi: float
    actual_kpi: float
    delta: float
    volume: int
    variance_contribution_score: float


class InvestigateRequest(BaseModel):
    z_threshold: float = Field(default=2.5, gt=0.0, le=20.0)
    seasonal: Literal["add", "mul"] = "add"
    min_sample_size: int = Field(default=100, ge=100, le=100000)
    top_k: int = Field(default=10, ge=1, le=50)
    refresh: bool = False


class InvestigationApiResponse(BaseModel):
    status: str
    metric_id: str
    metric_name: str
    domain: str
    slug: Optional[str] = None
    observations: int
    anomaly_count: int
    z_threshold: float
    seasonal: str
    dimensions: List[str]
    peak_event: Optional[AnomalyItem] = None
    anomalies: List[AnomalyItem] = Field(default_factory=list)
    slices: List[DimensionSliceItem] = Field(default_factory=list)
    time_series: List[TimeSeriesPoint] = Field(default_factory=list)
    artifacts: Dict[str, str] = Field(default_factory=dict)
    duration_seconds: float
    cache_hit: bool = False
    cache_backend: str = "memory"
    cache_ttl_remaining: Optional[int] = None


class CacheInvalidateResponse(BaseModel):
    status: str
    backend: str
    deleted: int
