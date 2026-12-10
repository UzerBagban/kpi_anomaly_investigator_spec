"""FastAPI application factory for the KPI Anomaly Investigator backend."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from ..config import config
from .cache import HybridCache
from .routes import router


def create_app(
    db_path: Optional[str] = None,
    reports_dir: Optional[str | Path] = None,
    cache: Optional[HybridCache] = None,
) -> FastAPI:
    """Builds and configures the FastAPI application instance."""
    app = FastAPI(
        title="KPI Anomaly & Variance Investigator API",
        version="1.0.0",
        description="FastAPI + Redis-cached backend for enterprise KPI anomaly detection and dimensional attribution.",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:4173",
            "http://127.0.0.1:4173",
        ],
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization"],
    )

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        content_type = response.headers.get("content-type", "")
        if "text/html" in content_type and request.url.path.startswith("/api/reports/"):
            response.headers.setdefault(
                "Content-Security-Policy",
                "default-src 'none'; style-src 'unsafe-inline'; img-src data: 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'self'",
            )
        return response

    app.state.db_path = str(db_path or config.db_path)
    app.state.reports_dir = Path(reports_dir or "reports").resolve()
    app.state.cache = cache or HybridCache(
        redis_url=config.redis.url,
        ttl_seconds=config.redis.ttl_seconds,
        key_prefix=config.redis.key_prefix,
    )

    app.include_router(router)
    return app


app = create_app()
