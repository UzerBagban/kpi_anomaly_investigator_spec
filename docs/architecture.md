# System Architecture (`architecture.md`)

The **Multi-Agent Enterprise KPI Anomaly & Variance Investigator** follows a four-layer, multi-agent architecture designed to detect KPI deviations, isolate dimensional root causes, and synthesize executive post-mortems.

---

## 1. High-Level Data & Agent Flow

```mermaid
flowchart TD
    subgraph Data_Ingestion["1. Data & Ingestion Layer"]
        EXT["External Sources (Wikimedia API, Binance API)"] -->|Scrapling Fetcher| SCR["src/data/scraper.py"]
        SCR -->|Granular Slices| RAW[("kpi_raw_events")]
        SCR -->|Hourly Rollups| STREAM[("kpi_stream")]
    end

    subgraph Detection["2. Detection Layer"]
        STREAM --> DA["Detection Agent (AnomalyDetector)"]
        DA -->|"Holt-Winters Baseline + |Z| > 2.5"| CHK{"Anomaly Flagged?"}
    end

    subgraph Orchestration_Investigation["3. Orchestration & Investigation Layer"]
        CHK -->|"Yes: AnomalyEvent"| CA["Coordination Agent (IncidentCoordinator)"]
        CA -->|Dispatch Investigation| IA["Investigation Agent (DrillDownEngine)"]
        IA -->|Parallel Parameterized SQL| RAW
        RAW -->|Slice Metrics| IA
        IA -->|Ranked DimensionVarianceSlice| CA
    end

    subgraph Reporting["4. Reporting & Alerting Layer"]
        CA -->|Synthesized Evidence| RA["Reporting Agent (PostMortemGenerator)"]
        RA -->|Charts + Narrative| OUT["Post-Mortem (Markdown / HTML / PDF)"]
        RA -->|Alerts| NOTIFY["Slack / Email / PagerDuty"]
    end
```

---

## 2. Agent & Component Responsibilities

### 2.1 Coordination Agent (`src/orchestration/coordinator.py` — `IncidentCoordinator`)
- Supervises the end-to-end incident lifecycle (`Detection` → `Investigation` → `Reporting`).
- Manages SLA budgets (MTTD $< 5$ min, MTTR $< 10$ min) and dispatches tasks between agents.

### 2.2 Detection Agent (`src/detection/detector.py` — `AnomalyDetector`)
- **Baseline Modeling**: Holt-Winters Triple Exponential Smoothing (Level $\ell_t$, Trend $b_t$, Seasonality $s_t$) to generate expected value $\hat{y}_t$.
- **Residual Scoring**: Computes rolling residual standard deviation $\sigma_t$ and Z-score $Z_t = (y_t - \hat{y}_t) / \sigma_t$.
- **Alerting**: Emits `AnomalyEvent` (`CRITICAL`, `MAJOR`, `MINOR`) when $|Z_t| > 2.5$ (`DetectionConfig.z_threshold`).

### 2.3 Investigation Agent (`src/investigation/drill_down.py` — `DrillDownEngine`)
- **Stage 1 (Temporal Localization)**: Aggregates volume, mean, and stddev around the incident timestamp.
- **Stage 2 (Parallel Dimensional Slicing)**: Evaluates primary dimensions (`region`, `device_type`/`client_os`, `payment_gateway`, etc.) in parallel read-only queries, filtering out slices below `MIN_SUPPORT_SAMPLE_SIZE` ($N < 100$).
- **Causal Variance Attribution**: Ranks `DimensionVarianceSlice` candidates by weighted contribution:
  $$\Delta_{\text{slice}} = \frac{|\text{Actual}_{\text{slice}} - \text{Expected}_{\text{slice}}| \times \text{Volume}_{\text{slice}}}{\sum |\text{Actual} - \text{Expected}| \times \text{Volume}}$$

### 2.4 Reporting Agent (`src/reporting/post_mortem.py` — `PostMortemGenerator`)
- Compiles VP-ready executive post-mortems containing:
  1. Incident header & severity
  2. 3-sentence executive summary
  3. Statistical proof (Holt-Winters baseline + $\pm 2.5\sigma$ corridor & Z-score plots via `matplotlib`)
  4. Dimensional Pareto breakdown & causal chain
  5. Prioritized action items
- Outputs Markdown, standalone HTML (`jinja2`), and PDF (`reportlab`).

---

## 3. Architectural Patterns (Industry Alignment)

Per `PRD_kpi_anomaly_investigator.md` and `scraped_research_summary.json`:
- **Dynamic Baselines (Uber F3 / Argos)**: Adaptive seasonal bands instead of brittle static thresholds.
- **Causal Attribution Ranking (Salesforce PyRCA)**: Contribution-weighted ranking over dimensional slices.
- **Automated Dimensional Decomposition (Monte Carlo)**: Hierarchical pruning across top dimensions to isolate localized vs. systemic incidents.
