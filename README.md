# Multi-Agent Enterprise KPI Anomaly & Variance Investigator

An autonomous, multi-agent AI framework for detecting, investigating, and reporting enterprise Key Performance Indicator (KPI) anomalies using **Holt-Winters** seasonal baseline modeling, dynamic $|Z| > 2.5$ error corridors, and parallel dimensional SQL drill-down investigations.

---

## Core Capabilities

- **Statistical Anomaly Detection (`src/detection/`)**: Models seasonal KPI baselines (Holt-Winters Triple Exponential Smoothing) and flags residuals exceeding $|Z| > 2.5$ ($\approx 98.8\%$ confidence interval) with severity classification (`CRITICAL`, `MAJOR`, `MINOR`).
- **Safe Dimensional SQL Drill-Down (`src/investigation/`)**: Executes parameterized, read-only SQL queries across dimensional slices (region, device type, traffic type, asset symbol/category) with allowlist validation, minimum sample support ($N \ge 100$), and weighted variance contribution scoring.
- **Executive Post-Mortem Reporting (`src/reporting/`)**: Generates VP-ready incident post-mortems in Markdown, standalone HTML (`jinja2`), and PDF (`reportlab`) with `matplotlib` baseline and Pareto charts.
- **Incident Orchestration & CLI (`src/orchestration/`, `src/main.py`)**: Supervises the end-to-end incident lifecycle from detection through root-cause attribution to report delivery, with a full CLI runner.
- **FastAPI Backend & Redis-Cached Dashboard (`src/api/`, `frontend/`)**: Provides a REST API with `HybridCache` (Redis with in-memory TTL fallback) and an interactive React + Vite + Tailwind + Recharts dashboard.
- **Live Telemetry Ingestion (`src/data/`)**: Harvests real hourly web traffic (Wikimedia REST API) and financial market klines (Binance API) via `scrapling` into SQLite (`data/kpi_metrics.db`).

---

## System Architecture

```mermaid
flowchart TD
    EXT["External Telemetry (Wikimedia & Binance APIs)"] -->|Scrapling Fetcher| SCR["src/data/scraper.py"]
    SCR -->|Granular Slices| RAW[("kpi_raw_events")]
    SCR -->|Hourly Rollups| STREAM[("kpi_stream")]
    STREAM --> DA["Detection Agent (AnomalyDetector)"]
    DA -->|"Holt-Winters + |Z| > 2.5"| CA["Coordination Agent (IncidentCoordinator)"]
    CA -->|Dispatch| IA["Investigation Agent (DrillDownEngine)"]
    IA -->|Parameterized SQL| RAW
    IA -->|Ranked DimensionVarianceSlice| CA
    CA -->|Synthesized Evidence| RA["Reporting Agent (PostMortemGenerator)"]
    RA --> OUT["Post-Mortem (Markdown / HTML / PDF)"]
```

See [docs/architecture.md](docs/architecture.md) and [docs/architecture.html](docs/architecture.html) for the full architecture breakdown and target SLAs (MTTD $< 5$ min, MTTR $< 10$ min).

---

## Project Structure

```text
kpi_anomaly_investigator_spec/
├── .env.example                        # Environment configuration template
├── pytest.ini                          # Pytest configuration (pythonpath = .)
├── requirements.txt                    # Python dependencies
├── requirements.lock                   # Pinned Python dependency lockfile
├── data/
│   └── kpi_metrics.db                  # Local SQLite database (kpi_stream & kpi_raw_events)
├── docs/                               # Detailed project documentation
│   ├── architecture.html               # Interactive HTML architecture overview
│   ├── architecture.md                 # System architecture & agent dataflow
│   ├── connection.md                   # DB connections, env vars & external APIs
│   ├── db_skeleton.md                  # Database schema, indices & target extensions
│   ├── plan.md                         # 5-phase implementation plan
│   ├── prds.md                         # Consolidated PRD summary
│   ├── project_stucture.md             # Module inventory & implementation status
│   ├── runbook.md                      # Operations runbook & troubleshooting
│   ├── security.md                     # SQL guardrails, secrets & compliance
│   └── testing.md                      # Current smoke tests & evaluation plan
├── frontend/                           # React + Vite + Tailwind + Recharts dashboard
│   ├── package.json                    # Frontend dependencies & scripts (dev, build, preview)
│   ├── vite.config.ts                  # Vite config (port 5173, /api proxy to :8000)
│   └── src/
│       ├── App.tsx                     # Main dashboard layout & state orchestration
│       ├── api/client.ts               # Typed API client for /api endpoints
│       ├── types/kpi.ts                # TypeScript interfaces matching API schemas
│       └── components/                 # HeaderBar, KpiSummaryCards, TimeSeriesChart,
│                                       # AnomalyTable, ParetoChart, DimensionTable, ReportDownloads
├── reports/                            # Generated post-mortem artifacts (MD, HTML, PDF, PNG, JSON)
├── src/
│   ├── config.py                       # AppConfig, DetectionConfig, InvestigationConfig, RedisConfig
│   ├── main.py                         # CLI entrypoint (python -m src.main --metric ...)
│   ├── api/
│   │   ├── app.py                      # FastAPI application factory & CORS config
│   │   ├── cache.py                    # HybridCache (Redis with in-memory TTL fallback)
│   │   ├── routes.py                   # /api endpoints (health, metrics, investigate, cache, reports)
│   │   └── schemas.py                  # Pydantic request/response models
│   ├── data/
│   │   ├── db.py                       # SQLite connection helper
│   │   └── scraper.py                  # Scrapling ingestion & DB table initialization
│   ├── detection/
│   │   └── detector.py                 # AnomalyEvent & AnomalyDetector (Holt-Winters)
│   ├── investigation/
│   │   └── drill_down.py               # DimensionVarianceSlice & DrillDownEngine
│   ├── orchestration/
│   │   └── coordinator.py              # IncidentCoordinator
│   └── reporting/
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
│   └── test_smoke.py                   # Smoke tests
├── 02_kpi_anomaly_investigator_spec.md # Original technical specification
└── PRD_kpi_anomaly_investigator.md     # Full Product Requirement Document (v1.0.0)
```

---

## Database Schema Overview

Two core tables are initialized in `data/kpi_metrics.db` by `src/data/scraper.py` (full details in [docs/db_skeleton.md](docs/db_skeleton.md)):

| Table | Purpose | Key Columns |
| :--- | :--- | :--- |
| `kpi_stream` | Hourly aggregated KPI stream for anomaly detection | `timestamp`, `metric_id`, `metric_name`, `domain`, `kpi_value`, `volume` |
| `kpi_raw_events` | Granular dimensional events for SQL drill-down | `timestamp`, `metric_id`, `domain`, `kpi_value`, `volume`, `dimension_1..3_name`, `dimension_1..3_value` |

---

## Quickstart

### 1. Installation
```bash
pip install -r requirements.txt
```

### 2. Environment Setup
```bash
copy .env.example .env
```

`src/config.py` loads `.env` automatically via `python-dotenv`. Key settings:

| Variable | Default | Description |
| :--- | :--- | :--- |
| `DB_DIALECT` | `sqlite` | Database dialect (`sqlite` or `postgresql`) |
| `DB_PATH` | `./data/kpi_metrics.db` | Local SQLite database path |
| `ANOMALY_Z_THRESHOLD` | `2.5` | Z-score anomaly threshold |
| `SEASONAL_PERIODS` | `24` | Seasonal cycle length (24 = hourly, 96 = 15-min) |
| `MIN_SUPPORT_SAMPLE_SIZE` | `100` | Minimum volume required for slice attribution |
| `STATEMENT_TIMEOUT_SECONDS` | `30` | Max SQL execution timeout |
| `REDIS_URL` | `redis://localhost:6379/0` | Redis cache URL (falls back to in-memory TTL cache if offline) |
| `REDIS_TTL_SECONDS` | `300` | Cache TTL in seconds |

### 3. Ingest Live Telemetry (Optional)
```bash
python -m src.data.scraper
```

### 4. Run the Web Dashboard (Backend + Frontend)
Start the FastAPI backend on port `8000`:
```bash
python -m uvicorn src.api.app:app --host 127.0.0.1 --port 8000
```
Start the React + Vite frontend on port `5173` (proxies `/api` to `127.0.0.1:8000`):
```bash
cd frontend
npm install
npm run dev
```

### 5. Run the CLI Pipeline (Optional)
```bash
python -m src.main --metric web_request_volume
```

### 6. Run Tests
```bash
pytest -q
```

---

## Implementation Roadmap

Progress is tracked in [docs/plan.md](docs/plan.md):

- **Phase 1 — Schema Alignment & Configuration Hygiene** *(Completed)*: `.env` loading in `src/config.py`, dependency updates in `requirements.txt`, `pytest.ini`, and parameterized `kpi_raw_events` alignment in `DrillDownEngine`.
- **Phase 2 — Holt-Winters Statistical Detection** *(Completed)*: `statsmodels` Holt-Winters modeling and `AnomalyEvent` emission in `src/detection/detector.py`.
- **Phase 3 — Safe Parallel SQL Drill-Down** *(Completed)*: Parallel read-only dimensional queries and weighted variance attribution scoring in `src/investigation/drill_down.py`.
- **Phase 4 — Executive Post-Mortem Reporting** *(Completed)*: `matplotlib` charts and Markdown, HTML (`jinja2`), and PDF (`reportlab`) report generation in `src/reporting/post_mortem.py`.
- **Phase 5 — End-to-End Orchestration, CLI & Web Dashboard** *(Completed)*: Wired `IncidentCoordinator`, CLI runner (`src/main.py`), FastAPI + `HybridCache` backend (`src/api/`), and React + Vite dashboard (`frontend/`).

---

## Documentation Index

- [Project Structure](docs/project_stucture.md)
- [System Architecture (Markdown)](docs/architecture.md) | [System Architecture (HTML)](docs/architecture.html)
- [Database Skeleton](docs/db_skeleton.md)
- [Connections & Integrations](docs/connection.md)
- [Security & Compliance](docs/security.md)
- [Product Requirements Summary](docs/prds.md) | [Full PRD](PRD_kpi_anomaly_investigator.md)
- [Original Technical Spec](02_kpi_anomaly_investigator_spec.md)
- [Implementation Plan](docs/plan.md)
- [Operations Runbook](docs/runbook.md)
- [Testing & Evaluation Guide](docs/testing.md)
