# Multi-Agent Enterprise KPI Anomaly & Variance Investigator

An autonomous, multi-agent AI framework for detecting, investigating, and reporting enterprise Key Performance Indicator (KPI) anomalies using **Holt-Winters** seasonal baseline modeling, dynamic $|Z| > 2.5$ error corridors, and parallel dimensional SQL drill-down investigations.

---

## Core Capabilities

- **Statistical Anomaly Detection (`src/detection/`)**: Models seasonal KPI baselines (Holt-Winters Triple Exponential Smoothing) and flags residuals exceeding $|Z| > 2.5$ ($\approx 98.8\%$ confidence interval) with severity classification (`CRITICAL`, `MAJOR`, `MINOR`).
- **Safe Dimensional SQL Drill-Down (`src/investigation/`)**: Executes parameterized, read-only SQL queries across dimensional slices (region, device type, traffic type, asset symbol/category) with allowlist validation, minimum sample support ($N \ge 100$), and weighted variance contribution scoring.
- **Executive Post-Mortem Reporting (`src/reporting/`)**: Generates VP-ready incident post-mortems in Markdown, standalone HTML (`jinja2`), and PDF (`reportlab`) with `matplotlib` baseline and Pareto charts.
- **Incident Orchestration (`src/orchestration/`)**: Supervises the end-to-end incident lifecycle from detection through root-cause attribution to report delivery.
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
├── src/
│   ├── config.py                       # AppConfig, DetectionConfig, InvestigationConfig (.env)
│   ├── data/
│   │   ├── db.py                       # SQLite connection helper
│   │   └── scraper.py                  # Scrapling ingestion & DB table initialization
│   ├── detection/
│   │   └── detector.py                 # AnomalyEvent & AnomalyDetector
│   ├── investigation/
│   │   └── drill_down.py               # DimensionVarianceSlice & DrillDownEngine
│   ├── orchestration/
│   │   └── coordinator.py              # IncidentCoordinator
│   └── reporting/
│       └── post_mortem.py              # PostMortemGenerator
├── tests/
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

### 3. Ingest Live Telemetry (Optional)
```bash
python -m src.data.scraper
```

### 4. Run Tests
```bash
pytest -q
python -m tests.test_smoke
```

---

## Implementation Roadmap

Progress is tracked in [docs/plan.md](docs/plan.md):

- **Phase 1 — Schema Alignment & Configuration Hygiene** *(Completed)*: `.env` loading in `src/config.py`, dependency updates in `requirements.txt`, `pytest.ini`, and parameterized `kpi_raw_events` alignment in `DrillDownEngine`.
- **Phase 2 — Holt-Winters Statistical Detection**: Replace rolling-window stub with `statsmodels` Holt-Winters modeling and `AnomalyEvent` emission.
- **Phase 3 — Safe Parallel SQL Drill-Down**: Execute parallel read-only queries and compute weighted variance attribution scores.
- **Phase 4 — Executive Post-Mortem Reporting**: Generate `matplotlib` charts and render Markdown, HTML (`jinja2`), and PDF (`reportlab`) reports.
- **Phase 5 — End-to-End Orchestration & CLI**: Wire `IncidentCoordinator` and add a CLI runner + integration tests.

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
