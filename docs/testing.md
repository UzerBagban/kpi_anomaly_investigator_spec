# Testing & Evaluation Guide (`testing.md`)

This document describes the current test suite and the validation strategy for upcoming implementation phases.

---

## 1. Current Test Suite (`tests/test_smoke.py`)

Run the smoke tests from the repository root:

```bash
python -m tests.test_smoke
```

### Covered Checks
| Test Function | What It Verifies |
| :--- | :--- |
| `test_imports_and_config` | `config.detection.z_threshold == 2.5` and `primary_dimensions` is non-empty. |
| `test_anomaly_detector_stub` | `AnomalyDetector.fit_and_detect` returns `is_anomaly` and flags a `25.0` spike after `~10.0` baseline values. |
| `test_drilldown_query_generation` | `DrillDownEngine.generate_slicing_query` includes the target metric and dimension. |
| `test_coordinator` | `IncidentCoordinator.process_incident` returns `status == "INCIDENT_TRIAGED"`. |

---

## 2. Planned Test Suites (Phases 2–5)

As core modules move from stubs to full implementations (see [plan.md](plan.md)), tests will be added using `pytest`:

| Phase | Planned Test File | Scope & Acceptance Criteria |
| :--- | :--- | :--- |
| **Phase 2** | `tests/test_detection.py` | Holt-Winters seasonal fit, short-series fallback, $|Z| > 2.5$ accuracy, severity classification (`CRITICAL`/`MAJOR`/`MINOR`), and false-positive rate $\le 5\%$ on `kpi_stream` data. |
| **Phase 3** | `tests/test_investigation.py` | Parameterized SQL generation, dimension allowlist enforcement (SQL injection rejection), `min_sample_size` ($N \ge 100$) filtering, and weighted variance contribution ranking on `kpi_raw_events`. |
| **Phase 4** | `tests/test_reporting.py` | `matplotlib` chart generation, Markdown/HTML (`jinja2`)/PDF (`reportlab`) rendering, and non-empty executive summary & Pareto tables. |
| **Phase 5** | `tests/test_e2e.py` | Full `IncidentCoordinator` pipeline against `data/kpi_metrics.db` verifying end-to-end latency within SLA ($< 5$ min detection, $< 10$ min report). |
