# Project Structure (`project_stucture.md`)

This document maps the repository layout, module responsibilities, and current implementation status.

---

## 1. Directory Tree

```text
kpi_anomaly_investigator_spec/
├── .env.example                        # Environment configuration template
├── .vscode/
│   └── settings.json                   # Editor/workspace settings
├── data/
│   └── kpi_metrics.db                  # Local SQLite database (kpi_stream & kpi_raw_events)
├── docs/                               # Structured project documentation
│   ├── architecture.html               # Interactive HTML system architecture overview
│   ├── architecture.md                 # System architecture & agent dataflow
│   ├── connection.md                   # DB connections, env vars, and external APIs
│   ├── db_skeleton.md                  # Database schema, indices, and target extensions
│   ├── plan.md                         # Phased implementation & verification plan
│   ├── prds.md                         # Consolidated Product Requirements summary
│   ├── project_stucture.md             # Repository structure & module inventory
│   ├── runbook.md                      # Operations runbook & usage guide
│   ├── security.md                     # SQL guardrails, secrets, and compliance controls
│   └── testing.md                      # Current smoke tests & planned evaluation suites
├── frontend/                           # React + Vite + Tailwind + Recharts dashboard
│   ├── package.json                    # Frontend dependencies & scripts
│   ├── vite.config.ts                  # Vite config (port 5173, /api proxy to :8000)
│   └── src/
│       ├── App.tsx                     # Main dashboard layout & state orchestration
│       ├── api/client.ts               # Typed API client for /api endpoints
│       ├── types/kpi.ts                # TypeScript interfaces matching API schemas
│       └── components/                 # Dashboard UI components
├── reports/                            # Generated post-mortem artifacts (MD, HTML, PDF, PNG, JSON)
├── src/
│   ├── __init__.py
│   ├── config.py                       # AppConfig, DetectionConfig, InvestigationConfig, RedisConfig
│   ├── main.py                         # CLI entrypoint (python -m src.main --metric ...)
│   ├── api/
│   │   ├── __init__.py
│   │   ├── app.py                      # FastAPI application factory & CORS config
│   │   ├── cache.py                    # HybridCache (Redis with in-memory TTL fallback)
│   │   ├── routes.py                   # /api endpoints (health, metrics, investigate, cache, reports)
│   │   └── schemas.py                  # Pydantic request/response models
│   ├── data/
│   │   ├── __init__.py
│   │   ├── db.py                       # SQLite connection helper (get_db_connection)
│   │   └── scraper.py                  # Scrapling ingestion (Wikimedia + Binance) & DB init
│   ├── detection/
│   │   ├── __init__.py
│   │   └── detector.py                 # AnomalyEvent & AnomalyDetector (Holt-Winters)
│   ├── investigation/
│   │   ├── __init__.py
│   │   └── drill_down.py               # DimensionVarianceSlice & DrillDownEngine
│   ├── orchestration/
│   │   ├── __init__.py
│   │   └── coordinator.py              # IncidentCoordinator
│   └── reporting/
│       ├── __init__.py
│       ├── post_mortem.py              # PostMortemGenerator (Markdown, HTML, PDF, charts)
│       └── templates/
│           └── post_mortem.html        # Jinja2 HTML report template
├── tests/
│   ├── test_api.py                     # FastAPI & HybridCache tests
│   ├── test_detection.py               # Holt-Winters anomaly detection tests
│   ├── test_e2e.py                     # End-to-end pipeline & CLI tests
│   ├── test_investigation.py           # Dimensional drill-down & scoring tests
│   ├── test_reporting.py               # Post-mortem report & chart generation tests
│   ├── test_security_hardening.py      # SQL guardrail & path/input security tests
│   └── test_smoke.py                   # Smoke tests for config, detector, drill-down, coordinator
├── 02_kpi_anomaly_investigator_spec.md # Original technical specification
├── PRD_kpi_anomaly_investigator.md     # Full Product Requirement Document (v1.0.0)
├── README.md                           # Quickstart and repository overview
├── pytest.ini                          # Pytest configuration (pythonpath = .)
├── requirements.lock                   # Pinned Python dependency lockfile
├── requirements.txt                    # Python dependencies
├── scraped_research.json               # Raw research metadata
└── scraped_research_summary.json       # Synthesized AIOps research findings
```

---

## 2. Module Responsibilities & Status

| Module | Primary Symbols | Current Status |
| :--- | :--- | :--- |
| `src/config.py` | `DetectionConfig`, `InvestigationConfig`, `RedisConfig`, `AppConfig`, `config` | Implemented (env-backed dataclasses with `load_dotenv()`) |
| `src/main.py` | CLI entrypoint (`python -m src.main`) | Implemented |
| `src/api/app.py`, `routes.py`, `cache.py`, `schemas.py` | `create_app`, `router`, `HybridCache`, Pydantic schemas | Implemented (FastAPI + Redis/in-memory cache) |
| `src/data/db.py` | `get_db_connection` | Implemented (SQLite) |
| `src/data/scraper.py` | `init_tables`, `scrape_web_traffic_telemetry`, `scrape_financial_telemetry`, `ingest_live_data` | Implemented (live ingestion into `data/kpi_metrics.db`) |
| `src/detection/detector.py` | `AnomalyEvent`, `AnomalyDetector` | Implemented (Holt-Winters seasonal modeling & Z-score detection) |
| `src/investigation/drill_down.py` | `DimensionVarianceSlice`, `DrillDownEngine` | Implemented (parameterized parallel SQL drill-down & variance scoring) |
| `src/reporting/post_mortem.py` | `PostMortemGenerator` | Implemented (Markdown, HTML, PDF & `matplotlib` charts) |
| `src/orchestration/coordinator.py` | `IncidentCoordinator` | Implemented (end-to-end incident lifecycle orchestration) |
| `frontend/` | `App.tsx`, `client.ts`, `kpi.ts`, dashboard components | Implemented (React + Vite + Tailwind + Recharts UI) |
| `tests/` | `test_api.py`, `test_detection.py`, `test_e2e.py`, `test_investigation.py`, `test_reporting.py`, `test_security_hardening.py`, `test_smoke.py` | Implemented (`pytest -q`) |
