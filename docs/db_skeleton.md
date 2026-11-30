# Database Skeleton (`db_skeleton.md`)

This document defines the database schema implemented in `src/data/scraper.py` (SQLite local store at `./data/kpi_metrics.db`) as well as the target enterprise schema extensions specified in `PRD_kpi_anomaly_investigator.md`.

---

## 1. Entity-Relationship Overview

```mermaid
erDiagram
    kpi_stream {
        INTEGER id PK
        TEXT timestamp
        TEXT metric_id
        TEXT metric_name
        TEXT domain
        REAL kpi_value
        INTEGER volume
    }

    kpi_raw_events {
        INTEGER id PK
        TEXT timestamp
        TEXT metric_id
        TEXT domain
        REAL kpi_value
        INTEGER volume
        TEXT dimension_1_name
        TEXT dimension_1_value
        TEXT dimension_2_name
        TEXT dimension_2_value
        TEXT dimension_3_name
        TEXT dimension_3_value
    }

    kpi_stream ||--o{ kpi_raw_events : "aggregated by (timestamp, metric_id, domain)"
```

---

## 2. Implemented Tables (`src/data/scraper.py`)

### 2.1 `kpi_stream` (Aggregated Time-Series Stream)
Used by the **Detection Agent** (`AnomalyDetector`) to model seasonal baselines and detect $|Z| > 2.5$ anomalies.

```sql
CREATE TABLE IF NOT EXISTS kpi_stream (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    metric_id TEXT NOT NULL,
    metric_name TEXT NOT NULL,
    domain TEXT NOT NULL,           -- 'web_traffic' or 'financial_market'
    kpi_value REAL NOT NULL,
    volume INTEGER NOT NULL,
    UNIQUE(timestamp, metric_id)
);

CREATE INDEX IF NOT EXISTS idx_kpi_stream_ts
    ON kpi_stream(timestamp, metric_id);
```

| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | `INTEGER` | `PRIMARY KEY AUTOINCREMENT` | Surrogate row identifier |
| `timestamp` | `TEXT` | `NOT NULL` | UTC timestamp (`YYYY-MM-DD HH:MM:SS`) |
| `metric_id` | `TEXT` | `NOT NULL`, `UNIQUE(timestamp, metric_id)` | Metric key (e.g., `web_request_volume`, `financial_trade_volume`) |
| `metric_name` | `TEXT` | `NOT NULL` | Human-readable metric title |
| `domain` | `TEXT` | `NOT NULL` | Source domain (`web_traffic` or `financial_market`) |
| `kpi_value` | `REAL` | `NOT NULL` | Aggregated KPI value for the time bucket |
| `volume` | `INTEGER` | `NOT NULL` | Total sample/transaction volume for the bucket |

---

### 2.2 `kpi_raw_events` (Granular Dimensional Events)
Used by the **Investigation Agent** (`DrillDownEngine`) for dimensional slicing and weighted variance attribution.

```sql
CREATE TABLE IF NOT EXISTS kpi_raw_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    metric_id TEXT NOT NULL,
    domain TEXT NOT NULL,
    kpi_value REAL NOT NULL,
    volume INTEGER NOT NULL,
    dimension_1_name TEXT,          -- e.g., 'region' or 'asset_symbol'
    dimension_1_value TEXT,
    dimension_2_name TEXT,          -- e.g., 'device_type' or 'asset_category'
    dimension_2_value TEXT,
    dimension_3_name TEXT,          -- e.g., 'traffic_type' or 'quote_currency'
    dimension_3_value TEXT
);

CREATE INDEX IF NOT EXISTS idx_raw_events_ts
    ON kpi_raw_events(timestamp, metric_id);
CREATE INDEX IF NOT EXISTS idx_raw_events_dim1
    ON kpi_raw_events(dimension_1_value);
CREATE INDEX IF NOT EXISTS idx_raw_events_dim2
    ON kpi_raw_events(dimension_2_value);
```

#### Dimensional Mapping by Domain

| Domain | `metric_id` | `dimension_1` | `dimension_2` | `dimension_3` |
| :--- | :--- | :--- | :--- | :--- |
| `web_traffic` | `web_request_volume` | `region` (`North_America_Global`, `Europe_Central`, `Asia_Pacific`, `Latin_America_Spain`, `Europe_West`) | `device_type` (`desktop`, `mobile-web`, `mobile-app`) | `traffic_type` (`user`, `spider`) |
| `financial_market` | `financial_trade_volume` | `asset_symbol` (`BTC`, `ETH`, `SOL`, `BNB`, `DOGE`) | `asset_category` (`Store_of_Value`, `Smart_Contracts`, etc.) | `quote_currency` (`USDT`) |

---

## 3. Planned / Target Schema Extensions (`PRD_kpi_anomaly_investigator.md`)

To support full Stage 1 & Stage 2 SQL drill-downs, incident persistence, and auditability in production (PostgreSQL), the following tables are planned:

1. **`kpi_historical_baselines`**: Pre-computed expected KPI & volume baselines keyed by `(metric_id, dimension_slice, day_of_week, hour_of_day)`.
2. **`incident_reports`**: Tracks detected anomalies (`timestamp`, `metric_id`, `z_score`, `severity`, `status`, `post_mortem_path`).
3. **`investigation_audit_log`**: Records every SQL query executed by `DrillDownEngine`, execution duration, row count, and variance contribution scores.

> [!NOTE]
> `src/investigation/drill_down.py` currently references a placeholder table `enterprise_metrics` in its stub SQL generator. Aligning this to query `kpi_raw_events` (and `kpi_stream`) is tracked in `docs/plan.md`.
