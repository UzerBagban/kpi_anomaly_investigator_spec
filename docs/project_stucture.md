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
├── src/
│   ├── __init__.py
│   ├── config.py                       # AppConfig, DetectionConfig, InvestigationConfig
│   ├── data/
│   │   ├── __init__.py
│   │   ├── db.py                       # SQLite connection helper (get_db_connection)
│   │   └── scraper.py                  # Scrapling ingestion (Wikimedia + Binance) & DB init
│   ├── detection/
│   │   ├── __init__.py
│   │   └── detector.py                 # AnomalyEvent & AnomalyDetector (rolling-window stub)
│   ├── investigation/
│   │   ├── __init__.py
│   │   └── drill_down.py               # DimensionVarianceSlice & DrillDownEngine (SQL stub)
│   ├── orchestration/
│   │   ├── __init__.py
│   │   └── coordinator.py              # IncidentCoordinator (lifecycle stub)
│   └── reporting/
│       ├── __init__.py
│       └── post_mortem.py              # PostMortemGenerator (Markdown stub)
├── tests/
│   └── test_smoke.py                   # Smoke tests for config, detector, drill-down, coordinator
├── 02_kpi_anomaly_investigator_spec.md # Original technical specification
├── PRD_kpi_anomaly_investigator.md     # Full Product Requirement Document (v1.0.0)
├── README.md                           # Quickstart and repository overview
├── requirements.txt                    # Python dependencies
├── scraped_research.json               # Raw research metadata
└── scraped_research_summary.json       # Synthesized AIOps research findings
```

---

## 2. Module Responsibilities & Status

| Module | Primary Symbols | Current Status |
| :--- | :--- | :--- |
| `src/config.py` | `DetectionConfig`, `InvestigationConfig`, `AppConfig`, `config` | Implemented (env-backed dataclasses; needs `load_dotenv()`) |
| `src/data/db.py` | `get_db_connection` | Implemented (SQLite) |
| `src/data/scraper.py` | `init_tables`, `scrape_web_traffic_telemetry`, `scrape_financial_telemetry`, `ingest_live_data` | Implemented (live ingestion into `data/kpi_metrics.db`) |
| `src/detection/detector.py` | `AnomalyEvent`, `AnomalyDetector` | Stub (uses rolling mean/std; Holt-Winters pending) |
| `src/investigation/drill_down.py` | `DimensionVarianceSlice`, `DrillDownEngine` | Stub (SQL string builder only; execution & scoring pending) |
| `src/reporting/post_mortem.py` | `PostMortemGenerator` | Stub (Markdown summary only; HTML, PDF, charts pending) |
| `src/orchestration/coordinator.py` | `IncidentCoordinator` | Stub (returns static `INCIDENT_TRIAGED` dict) |
| `tests/test_smoke.py` | `test_imports_and_config`, `test_anomaly_detector_stub`, `test_drilldown_query_generation`, `test_coordinator` | Passing (`python -m tests.test_smoke`) |
