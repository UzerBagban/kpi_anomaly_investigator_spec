# Operations Runbook & Usage Guide (`runbook.md`)

This runbook covers local setup, live telemetry ingestion, smoke verification, and operational troubleshooting for the **Multi-Agent Enterprise KPI Anomaly & Variance Investigator**.

---

## 1. Local Environment Setup

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Create local environment file
copy .env.example .env
```

Key environment variables in `.env` (see [connection.md](connection.md)):
- `DB_PATH=./data/kpi_metrics.db`
- `ANOMALY_Z_THRESHOLD=2.5`
- `SEASONAL_PERIODS=24`
- `MIN_SUPPORT_SAMPLE_SIZE=100`
- `STATEMENT_TIMEOUT_SECONDS=30`

---

## 2. Running Live Data Ingestion

To populate or refresh `data/kpi_metrics.db` with live Wikimedia web traffic and Binance financial klines via `scrapling`:

```bash
python -m src.data.scraper
```

This executes `ingest_live_data()` in `src/data/scraper.py`:
1. Initializes `kpi_stream` and `kpi_raw_events` tables and indices.
2. Fetches hourly web traffic (`days_back=7`) and financial klines (`hours_back=168`).
3. Inserts granular slices into `kpi_raw_events` and rolls up hourly totals into `kpi_stream`.
4. Prints a summary of ingested `metric_id` counts and timestamp ranges.

---

## 3. Running Smoke Tests

```bash
python -m tests.test_smoke
```

Expected output:
```text
All smoke tests passed successfully!
```

---

## 4. Troubleshooting

| Symptom | Likely Cause | Resolution |
| :--- | :--- | :--- |
| `ModuleNotFoundError: No module named 'scrapling'` | `scrapling` is not yet listed in `requirements.txt` | Run `pip install scrapling` (tracked in Phase 1 of [plan.md](plan.md)). |
| `Error fetching ...` during `scraper.py` run | Network timeout (`timeout=12`) or upstream rate limit | Retry ingestion; verify outbound HTTPS access to `wikimedia.org` and `api.binance.com`. |
| `.env` overrides not applied | `python-dotenv` is not yet called in `src/config.py` | Export env vars in your shell, or complete Phase 1 `load_dotenv()` task. |
| Drill-down query fails on `enterprise_metrics` | `DrillDownEngine` stub references placeholder table | Align queries to `kpi_raw_events` / `kpi_stream` (Phase 1). |
