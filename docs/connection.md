# Connections & External Integrations (`connection.md`)

This document describes all database connections, external data sources, and configuration bindings used by the project.

---

## 1. Environment Configuration (`.env` / `src/config.py`)

Configuration is loaded via `src/config.py` (`AppConfig`, `DetectionConfig`, `InvestigationConfig`) using environment variables defined in `.env.example`:

| Variable | Default | Description |
| :--- | :--- | :--- |
| `APP_ENV` | `development` | Runtime environment (`development`, `staging`, `production`) |
| `LOG_LEVEL` | `INFO` | Application logging verbosity |
| `DB_DIALECT` | `sqlite` | Target database dialect (`sqlite` or `postgresql`) |
| `DB_PATH` | `./data/kpi_metrics.db` | Local SQLite database file path |
| `POSTGRES_URL` | *(commented out)* | PostgreSQL connection URI for staging/production |
| `ANOMALY_Z_THRESHOLD` | `2.5` | Z-score threshold for flagging anomalies |
| `CONFIDENCE_INTERVAL` | `0.988` | Corresponding statistical confidence level |
| `SEASONAL_PERIODS` | `24` | Seasonal cycle length (`24` for hourly, `96` for 15-min) |
| `MIN_SUPPORT_SAMPLE_SIZE` | `100` | Minimum sample volume required for slice alerts |
| `MAX_DRILLDOWN_DIMENSIONS` | `5` | Max dimensions evaluated per investigation |
| `STATEMENT_TIMEOUT_SECONDS` | `30` | Max execution timeout for diagnostic SQL queries |

---

## 2. Database Connections

### 2.1 Local Development (SQLite)
Implemented in `src/data/db.py`:
- **Function**: `get_db_connection(db_path: Optional[str] = None) -> sqlite3.Connection`
- **Target**: Resolves `db_path` or `DB_PATH` env var (defaults to `./data/kpi_metrics.db`).
- **Behavior**: Automatically creates parent directories if missing and sets `conn.row_factory = sqlite3.Row` for dict-like row access.

### 2.2 Staging / Production (PostgreSQL via SQLAlchemy)
- **Driver/ORM**: `sqlalchemy>=2.0.0` (declared in `requirements.txt`).
- **Connection String**: `POSTGRES_URL=postgresql://user:password@localhost:5432/enterprise_kpi`.
- **Execution Mode**: Planned read-only transaction / read-replica routing with `STATEMENT_TIMEOUT_SECONDS=30` enforcement.

---

## 3. External Data Ingestion Connections (`src/data/scraper.py`)

Data ingestion uses `scrapling.Fetcher` with a 12-second HTTP timeout (`timeout=12`) to pull live operational and financial telemetry:

| Source | Endpoint Pattern | Domain | Cadence / Window |
| :--- | :--- | :--- | :--- |
| **Wikimedia REST API** | `https://wikimedia.org/api/rest_v1/metrics/pageviews/aggregate/{proj}/{access}/{agent}/hourly/{start}/{end}` | `web_traffic` | Hourly (`days_back=7` in `ingest_live_data`) |
| **Binance Public API** | `https://api.binance.com/api/v3/klines?symbol={pair}&interval=1h&limit={hours_back}` | `financial_market` | Hourly (`hours_back=168` in `ingest_live_data`) |

---

## 4. Planned Notification & Alerting Channels (`PRD_kpi_anomaly_investigator.md`)

Not yet implemented in code; specified for the Reporting & Alerting layer:
- **Slack / Email / PagerDuty**: Dispatching incident alerts and links to generated Markdown/HTML/PDF post-mortems.
