"""Integration and security tests for the FastAPI + Redis/Memory cache backend."""
from __future__ import annotations

from pathlib import Path
from fastapi.testclient import TestClient

from src.api.app import create_app
from src.api.cache import HybridCache


def _make_client(tmp_path: Path) -> TestClient:
    # Force deterministic in-memory fallback for unit tests by pointing to an unused port
    cache = HybridCache(redis_url="redis://127.0.0.1:63999/0", ttl_seconds=120)
    app = create_app(
        db_path="data/kpi_metrics.db",
        reports_dir=tmp_path / "reports",
        cache=cache,
    )
    return TestClient(app)


def test_health_endpoint(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    res = client.get("/api/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["cache_backend"] == "memory"
    assert body["redis_connected"] is False


def test_list_metrics_and_cache_hit(tmp_path: Path) -> None:
    client = _make_client(tmp_path)
    res1 = client.get("/api/metrics")
    assert res1.status_code == 200
    metrics = res1.json()
    metric_ids = {m["metric_id"] for m in metrics}
    assert {"web_request_volume", "financial_trade_volume"}.issubset(metric_ids)

    res2 = client.get("/api/metrics")
    assert res2.status_code == 200
    assert res2.json() == metrics


def test_investigate_metric_caching_and_invalidation(tmp_path: Path) -> None:
    client = _make_client(tmp_path)

    first = client.post(
        "/api/metrics/web_request_volume/investigate",
        json={"z_threshold": 2.5, "seasonal": "add", "min_sample_size": 100, "top_k": 10},
    )
    assert first.status_code == 200
    p1 = first.json()
    assert p1["status"] == "INCIDENT_INVESTIGATED"
    assert p1["cache_hit"] is False
    assert p1["observations"] == 169
    assert len(p1["time_series"]) == 169
    assert len(p1["slices"]) > 0
    assert "html" in p1["artifacts"]

    # Second call should hit cache
    second = client.post(
        "/api/metrics/web_request_volume/investigate",
        json={"z_threshold": 2.5, "seasonal": "add", "min_sample_size": 100, "top_k": 10},
    )
    assert second.status_code == 200
    p2 = second.json()
    assert p2["cache_hit"] is True
    assert p2["slug"] == p1["slug"]

    # Download generated HTML & JSON audit artifacts
    html_res = client.get(p1["artifacts"]["html"])
    assert html_res.status_code == 200
    assert "text/html" in html_res.headers["content-type"]

    # Invalidate cache
    inv = client.post("/api/cache/invalidate")
    assert inv.status_code == 200
    assert inv.json()["deleted"] >= 1


def test_rejects_invalid_metric_id_and_path_traversal(tmp_path: Path) -> None:
    client = _make_client(tmp_path)

    bad_metric = client.post(
        "/api/metrics/bad'; DROP TABLE kpi_stream;--/investigate",
        json={"z_threshold": 2.5, "seasonal": "add"},
    )
    assert bad_metric.status_code == 422

    bad_artifact = client.get("/api/reports/..%2F..%2Fetc%2Fpasswd/html")
    assert bad_artifact.status_code in (404, 422)
