# Security & Compliance Specification (`security.md`)

This document outlines the security posture, SQL execution guardrails, data privacy controls, and current security gaps in the **Multi-Agent Enterprise KPI Anomaly & Variance Investigator**.

---

## 1. SQL Execution Guardrails (Investigation Agent)

Because the Investigation Agent constructs and executes analytical SQL queries (`src/investigation/drill_down.py`), strict sandboxing is required:

1. **Parameterized Queries & Identifier Allowlisting**:
   - **Implemented Control**: `DrillDownEngine.generate_slicing_query` uses bound SQL parameters (`?`) for all filter values and validates `metric_id`, `timestamp`, and dimension names against strict allowlists (`InvestigationConfig.primary_dimensions` / `allowed_dimensions`) and identifier regexes.
2. **Read-Only Execution**:
   - **Implemented Control**: SQLite investigation connections enforce `?mode=ro` URI mode, `PRAGMA query_only = ON;` (including on externally supplied connections), and `set_progress_handler` timeout cancellation (`STATEMENT_TIMEOUT_SECONDS`). Production PostgreSQL deployments should additionally enforce `SET TRANSACTION READ ONLY` against read-replicas.
3. **Resource & Timeout Limits**:
   - Enforce `STATEMENT_TIMEOUT_SECONDS` (default `30` in `src/config.py`) and `LIMIT` clauses to prevent runaway scans or production DB degradation.
4. **Dimensional Cardinality Pruning**:
   - Enforce `MAX_DRILLDOWN_DIMENSIONS` (default `5`) and `MIN_SUPPORT_SAMPLE_SIZE` (default `100`) to prevent combinatorial query explosion and noisy low-volume alerts.

---

## 2. Secrets & Credential Management

- **Environment Variables**: Credentials (such as `POSTGRES_URL`) must be supplied via `.env` (git-ignored) or a secrets manager, never hardcoded in `src/`.
- **Template**: `.env.example` contains only non-sensitive defaults and placeholder URIs.

---

## 3. Data Privacy, Anonymization & Compliance

Per `02_kpi_anomaly_investigator_spec.md` and `PRD_kpi_anomaly_investigator.md`:
- **PII Sanitization**: Telemetry ingested into `kpi_stream` and `kpi_raw_events` must contain aggregated KPIs and non-PII dimensional attributes (region, device type, asset symbol). Any sensitive fields must be masked before post-mortem generation.
- **Role-Based Access Control (RBAC)**: Post-mortem generation and enterprise warehouse access should be gated by role in production deployments.
- **Audit Logging**: All anomaly detections, generated SQL queries, and post-mortem exports must be logged for SOC2/GDPR auditability.
- **Grounded Reporting (Anti-Hallucination)**: Every statistical claim or root-cause attribution in `PostMortemGenerator` outputs must link directly to an executed SQL result dataset.

---

## 4. Network & External Ingestion Security

- `src/data/scraper.py` fetches public HTTPS endpoints (`wikimedia.org`, `api.binance.com`) with explicit `timeout=12` bounds and exception handling.
- Production deployments should enforce TLS verification, outbound allowlisting, and rate-limit backoff.
