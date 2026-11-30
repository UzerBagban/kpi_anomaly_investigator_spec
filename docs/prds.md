# Product Requirements Summary (`prds.md`)

This document consolidates the core product requirements from [PRD_kpi_anomaly_investigator.md](../PRD_kpi_anomaly_investigator.md) (v1.0.0) and [02_kpi_anomaly_investigator_spec.md](../02_kpi_anomaly_investigator_spec.md).

---

## 1. Problem Statement & Vision

When critical enterprise KPIs (checkout conversion, web traffic, API latency, financial trade volume) deviate anomalously:
- Static thresholds generate high false-positive noise or miss seasonal shifts.
- Manual SQL slicing across dimensions (`region`, `device_type`, `payment_gateway`) takes hours to days.
- Translating raw telemetry into VP-ready post-mortems is slow and inconsistent.

**Goal**: Deliver an autonomous multi-agent system that detects anomalies in **< 5 minutes**, isolates dimensional root causes via parallel SQL drill-downs, and generates **VP-ready executive post-mortems** in **< 10 minutes**.

---

## 2. Target Personas

| Persona | Primary Need |
| :--- | :--- |
| **VP of Operations / Business Ops** | Immediate visibility into business impact, exposure, and prioritized remediation steps. |
| **Data Engineering / Analytics Lead** | Automated diagnosis of metric pipeline degradation and dimension-level shifts. |
| **Site Reliability Engineer (SRE)** | Fast MTTD/MTTR, explainable causal chains, and reproducible drill-down SQL queries. |

---

## 3. Functional Requirements (FR)

| ID | Requirement | Target Implementation |
| :--- | :--- | :--- |
| **FR-1** | **Automated KPI Stream Ingestion**: Support micro-batch/streaming ingestion down to 15-min/hourly intervals. | `src/data/scraper.py`, `src/data/db.py` |
| **FR-2** | **Baseline Modeling & Training**: Fit Holt-Winters ($\alpha, \beta, \gamma$) over historical seasonal cycles. | `src/detection/detector.py` |
| **FR-3** | **Statistical Filtering & Suppression**: Enforce minimum sample size ($N \ge 100$) to prevent low-volume false alerts. | `DetectionConfig.min_sample_size` |
| **FR-4** | **Dynamic Dimension Pruning**: Prioritize top variance drivers (max 5 dimensions) to avoid cardinality explosion. | `InvestigationConfig.max_drilldown_dimensions` |
| **FR-5** | **Safe SQL Execution Engine**: Execute parameterized, read-only SQL with statement timeouts (`30s`). | `src/investigation/drill_down.py` |
| **FR-6** | **Causal Attribution Ranking**: Rank root-cause slices by weighted percentage impact on total variance. | `DimensionVarianceSlice` |
| **FR-7** | **Multi-Format Post-Mortem Delivery**: Render reports in Markdown, standalone HTML, and PDF with charts. | `src/reporting/post_mortem.py` |

---

## 4. Non-Functional Requirements (NFR) & Acceptance Criteria

| Metric | Target |
| :--- | :--- |
| **Detection Latency (MTTD)** | $< 5$ minutes |
| **Investigation & Report (MTTR)** | $< 10$ minutes |
| **Anomaly Recall / False Positive Rate** | $\ge 95\%$ recall, $\le 5\%$ FPR |
| **Investigation Coverage** | $> 95\%$ of configured primary dimensions |
| **Security & Compliance** | Read-only SQL, PII masking, audit logging (SOC2/GDPR) |
