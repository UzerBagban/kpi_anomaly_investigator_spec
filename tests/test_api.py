"""Integration and security tests for the FastAPI + Redis/Memory cache backend."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List
from fastapi.testclient import TestClient

from src.api.app import create_app
from src.api.cache import HybridCache


class _FakeRedisClient:
    """In-memory fake matching the redis.Redis methods used by HybridCache."""

    def __init__(self) -> None:
        self.store: Dict[str, str] = {}

    def ping(self) -> bool:
        return True

    def get(self, key: str) -> str | None:
        return self.store.get(key)

    def set(self, key: str, value: str, ex: int | None = None) -> bool:
        self.store[key] = value
        return True

    def ttl(self, key: str) -> int:
        return 120 if key in self.store else -2

    def scan_iter(self, match: str = "*", count: int = 200) -> List[str]:
        prefix = match[:-1] if match.endswith("*") else match
        return [k for k in list(self.store.keys()) if k.startswith(prefix)]

    def delete(self, *keys: str) -> int:
        removed = 0
        for k in keys:
            if k in self.store:
                del self.store[k]
                removed += 1
        return removed


def _make_client(tmp_path: Path, redis_client: Any = None) -> TestClient:
    # Force deterministic in-memory fallback unless a fake Redis client is injected
    cache = HybridCache(
        redis_url="redis://127.0.0.1:63999/0",
        ttl_seconds=120,
        redis_client=redis_client,
    )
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
    assert p1["anomaly_count"] > 0
    assert len(p1["anomalies"]) == p1["anomaly_count"]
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
    assert len(p2["anomalies"]) == p1["anomaly_count"]

    # refresh=True bypasses cache
    refreshed = client.post(
        "/api/metrics/web_request_volume/investigate",
        json={
            "z_threshold": 2.5,
            "seasonal": "add",
            "min_sample_size": 100,
            "top_k": 10,
            "refresh": True,
        },
    )
    assert refreshed.status_code == 200
    assert refreshed.json()["cache_hit"] is False

    # Download generated HTML artifact
    html_res = client.get(p1["artifacts"]["html"])
    assert html_res.status_code == 200
    assert "text/html" in html_res.headers["content-type"]

    # Invalidate cache
    inv = client.post("/api/cache/invalidate")
    assert inv.status_code == 200
    assert inv.json()["deleted"] >= 1


def test_get_investigate_no_anomaly_and_unknown_metric(tmp_path: Path) -> None:
    client = _make_client(tmp_path)

    get_res = client.get("/api/metrics/web_request_volume/investigate?z_threshold=2.5&seasonal=add")
    assert get_res.status_code == 200
    assert get_res.json()["anomaly_count"] > 0

    no_anom = client.get("/api/metrics/web_request_volume/investigate?z_threshold=15.0&seasonal=add")
    assert no_anom.status_code == 200
    body = no_anom.json()
    assert body["status"] == "NO_ANOMALY"
    assert body["anomaly_count"] == 0
    assert body["anomalies"] == []

    missing = client.get("/api/metrics/nonexistent_metric_999/investigate")
    assert missing.status_code == 404


def test_redis_backend_hit_stats_and_invalidation(tmp_path: Path) -> None:
    fake_redis = _FakeRedisClient()
    client = _make_client(tmp_path, redis_client=fake_redis)

    h1 = client.get("/api/health").json()
    assert h1["cache_backend"] == "redis"
    assert h1["redis_connected"] is True

    r1 = client.post(
        "/api/metrics/web_request_volume/investigate",
        json={"z_threshold": 2.5, "seasonal": "add"},
    ).json()
    assert r1["cache_hit"] is False
    assert r1["cache_backend"] == "redis"

    r2 = client.post(
        "/api/metrics/web_request_volume/investigate",
        json={"z_threshold": 2.5, "seasonal": "add"},
    ).json()
    assert r2["cache_hit"] is True
    assert r2["cache_backend"] == "redis"

    h2 = client.get("/api/health").json()
    assert h2["cached_keys"] == 1

    inv = client.post("/api/cache/invalidate").json()
    assert inv["backend"] == "redis"
    assert inv["deleted"] == 1


def test_rejects_invalid_metric_id_and_path_traversal(tmp_path: Path) -> None:
    client = _make_client(tmp_path)

    bad_metric = client.post(
        "/api/metrics/bad'; DROP TABLE kpi_stream;--/investigate",
        json={"z_threshold": 2.5, "seasonal": "add"},
    )
    assert bad_metric.status_code == 422

    bad_artifact = client.get("/api/reports/..%2F..%2Fetc%2Fpasswd/html")
    assert bad_artifact.status_code in (404, 422)


def test_security_headers_health_redaction_and_auth_token(tmp_path: Path, monkeypatch) -> None:
    client = _make_client(tmp_path)
    health_res = client.get("/api/health")
    assert health_res.status_code == 200
    assert "db_path" not in health_res.json()
    assert health_res.headers.get("x-content-type-options") == "nosniff"
    assert health_res.headers.get("x-frame-options") == "SAMEORIGIN"

    # HTML report carries restrictive CSP
    inv_res = client.post(
        "/api/metrics/web_request_volume/investigate",
        json={"z_threshold": 2.5, "seasonal": "add"},
    )
    html_url = inv_res.json()["artifacts"]["html"]
    html_res = client.get(html_url)
    assert html_res.status_code == 200
    assert "default-src 'none'" in html_res.headers.get("content-security-policy", "")

    # API_AUTH_TOKEN protects /api/cache/invalidate
    monkeypatch.setenv("API_AUTH_TOKEN", "super-secret-token")
    assert client.post("/api/cache/invalidate").status_code == 401
    assert (
        client.post(
            "/api/cache/invalidate",
            headers={"Authorization": "Bearer wrong-token"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/cache/invalidate",
            headers={"Authorization": "Bearer super-secret-token"},
        ).status_code
        == 200
    )


def test_hybrid_cache_bounds_memory_entries() -> None:
    cache = HybridCache(
        redis_url="redis://127.0.0.1:63999/0",
        ttl_seconds=120,
        max_memory_entries=2,
    )
    cache.set("k1", {"v": 1}, ttl_seconds=10)
    cache.set("k2", {"v": 2}, ttl_seconds=20)
    cache.set("k3", {"v": 3}, ttl_seconds=30)
    assert cache.stats()["cached_keys"] == 2
    assert cache.get("k1").hit is False
    assert cache.get("k2").hit is True
    assert cache.get("k3").hit is True


def test_z_threshold_cache_key_precision_and_metric_id_validation(tmp_path: Path) -> None:
    client = _make_client(tmp_path)

    r1 = client.post(
        "/api/metrics/web_request_volume/investigate",
        json={"z_threshold": 2.5001, "seasonal": "add"},
    )
    assert r1.status_code == 200
    assert r1.json()["cache_hit"] is False
    assert r1.json()["z_threshold"] == 2.5001

    r2 = client.post(
        "/api/metrics/web_request_volume/investigate",
        json={"z_threshold": 2.5004, "seasonal": "add"},
    )
    assert r2.status_code == 200
    assert r2.json()["cache_hit"] is False
    assert r2.json()["z_threshold"] == 2.5004

    # Metric ID starting with a digit must be rejected with 422 to match DrillDownEngine
    bad_start = client.post(
        "/api/metrics/1_requests/investigate",
        json={"z_threshold": 2.5, "seasonal": "add"},
    )
    assert bad_start.status_code == 422
