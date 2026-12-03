# Implementation Plan (`plan.md`)

This plan bridges the current scaffolding in `src/` to the full specification in `PRD_kpi_anomaly_investigator.md`.

---

## Phase 1: Schema Alignment & Configuration Hygiene
**Goal**: Ensure all modules share a consistent database contract and load environment config cleanly.
- [x] Load `.env` automatically via `python-dotenv` in `src/config.py` and add `DB_DIALECT` / `POSTGRES_URL` fields.
- [x] Align `src/investigation/drill_down.py` with the actual `kpi_raw_events` and `kpi_stream` schema in `src/data/scraper.py` (replacing the placeholder `enterprise_metrics` table reference).
- [x] Add `scrapling` and `pytest` to `requirements.txt`.

**Verification**: `python -m tests.test_smoke` passes; config loads `.env` overrides.

---

## Phase 2: Holt-Winters Statistical Detection (`src/detection/detector.py`)
**Goal**: Replace the rolling-window stub with true seasonal modeling and `AnomalyEvent` emission.
- [x] Implement `statsmodels.tsa.holtwinters.ExponentialSmoothing` (with additive/multiplicative seasonality and graceful fallback when `len(series) < 2 * seasonal_periods`).
- [x] Compute rolling residual standard deviation ($\sigma_t$) and $|Z_t| > z\_threshold$ flagging.
- [x] Emit structured `AnomalyEvent` objects with severity classification (`CRITICAL`, `MAJOR`, `MINOR`).
- [x] Add unit tests in `tests/test_detection.py` covering synthetic seasonal series and real `kpi_stream` data from `data/kpi_metrics.db`.

---

## Phase 3: Safe Parallel SQL Drill-Down (`src/investigation/drill_down.py`)
**Goal**: Execute safe, parameterized dimensional slicing and rank root causes.
- [x] Replace f-string SQL interpolation with parameterized queries and an explicit dimension allowlist.
- [x] Enforce read-only connections, `statement_timeout_seconds`, and `min_sample_size` ($N \ge 100$) filtering.
- [x] Implement Stage 1 (temporal localization) and Stage 2 (parallel dimensional slicing via `concurrent.futures`).
- [x] Compute weighted variance contribution scores and return ranked `DimensionVarianceSlice` results.
- [x] Add unit/integration tests in `tests/test_investigation.py` using `data/kpi_metrics.db`.

---

## Phase 4: Executive Post-Mortem Reporting (`src/reporting/post_mortem.py`)
**Goal**: Generate VP-ready Markdown, HTML, and PDF post-mortems with statistical visuals.
- [x] Generate time-series baseline + $\pm 2.5\sigma$ corridor plots and dimensional Pareto charts using `matplotlib`.
- [x] Expand `PostMortemGenerator` to render:
  - Markdown report
  - Standalone HTML report (`jinja2`)
  - Executive PDF report (`reportlab`)
- [x] Add tests verifying output file generation and non-empty chart/table sections.

---

## Phase 5: End-to-End Orchestration & CLI (`src/orchestration/coordinator.py`)
**Goal**: Wire all four agents into an automated pipeline.
- [ ] Update `IncidentCoordinator` to run `AnomalyDetector` → `DrillDownEngine` → `PostMortemGenerator` against `kpi_stream` and `kpi_raw_events`.
- [ ] Add a CLI entrypoint (e.g., `python -m src.main --metric web_request_volume`) for end-to-end runs.
- [ ] Add end-to-end integration tests in `tests/test_e2e.py` verifying detection, attribution, and report artifacts.
