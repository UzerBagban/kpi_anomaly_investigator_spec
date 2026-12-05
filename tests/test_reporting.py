"""Unit and integration tests for Phase 4 executive post-mortem reporting."""
from __future__ import annotations

import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from reportlab.lib.utils import ImageReader

from src.detection import AnomalyDetector, AnomalyEvent
from src.investigation import DimensionVarianceSlice, DrillDownEngine
from src.reporting import PostMortemArtifacts, PostMortemGenerator

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
REAL_DB_PATH = Path(__file__).resolve().parents[1] / "data" / "kpi_metrics.db"


def _make_detection_df(n: int = 48) -> tuple[pd.DataFrame, AnomalyEvent]:
    rng = np.random.default_rng(123)
    t = np.arange(n, dtype=np.float64)
    idx = pd.date_range("2026-11-24 00:00:00", periods=n, freq="h")
    values = 1000.0 + 50.0 * np.sin(2.0 * np.pi * t / 24.0) + rng.normal(0.0, 4.0, size=n)
    values[-4] = 620.0  # Sharp drop anomaly
    series = pd.Series(values, index=idx)

    detector = AnomalyDetector(z_threshold=2.5, seasonal_periods=24, min_sample_size=100)
    df = detector.fit_and_detect(series)
    events = detector.extract_events(df, metric_name="checkout_rate", only_anomalies=True)
    peak_event = max(events, key=lambda e: abs(e.z_score))
    return df, peak_event


def _make_slices(count: int = 10) -> list[DimensionVarianceSlice]:
    # Intentionally unsorted order to verify sorting descending by variance_contribution_score
    raw_weights = [float(i + 1) for i in range(count)]
    total_w = sum(raw_weights)
    slices = []
    for i, w in enumerate(raw_weights):
        slices.append(
            DimensionVarianceSlice(
                dimension_name="region" if i % 2 == 0 else "payment_gateway",
                dimension_value=f"seg_{i}",
                expected_kpi=100.0,
                actual_kpi=100.0 - (i + 1) * 3.0,
                delta=-(i + 1) * 3.0,
                volume=500 + i * 100,
                variance_contribution_score=w / total_w,
            )
        )
    return slices


class TestChartsGeneration:
    def test_timeseries_chart_generation_and_dimensions(self, tmp_path: Path):
        df, _ = _make_detection_df()
        gen = PostMortemGenerator()
        png_path = gen.plot_timeseries(
            detection_df=df,
            output_dir=tmp_path,
            slug="checkout_rate_incident",
            z_threshold=2.5,
            metric_name="Checkout Conversion Rate",
        )
        assert png_path.exists()
        raw = png_path.read_bytes()
        assert raw.startswith(PNG_SIGNATURE)
        assert len(raw) > 5_000
        width, height = ImageReader(str(png_path)).getSize()
        assert (width, height) == (1500, 780)  # figsize=(10, 5.2) @ dpi=150

    def test_timeseries_empty_df_fallback(self, tmp_path: Path):
        gen = PostMortemGenerator()
        empty_df = pd.DataFrame(columns=["actual", "expected", "upper_bound", "lower_bound", "z_score", "is_anomaly"])
        png_path = gen.plot_timeseries(
            detection_df=empty_df,
            output_dir=tmp_path,
            slug="empty_series",
            z_threshold=2.5,
            metric_name="Empty Metric",
        )
        assert png_path.exists()
        assert png_path.read_bytes().startswith(PNG_SIGNATURE)

    def test_pareto_chart_with_other_tail_and_empty_fallback(self, tmp_path: Path):
        gen = PostMortemGenerator(top_pareto_slices=8)
        slices = _make_slices(count=11)  # > 8 triggers "Other (Tail)" grouping
        png_path = gen.plot_pareto(
            slices=slices,
            output_dir=tmp_path,
            slug="pareto_tail",
            metric_name="Checkout Conversion Rate",
        )
        assert png_path.exists()
        raw = png_path.read_bytes()
        assert raw.startswith(PNG_SIGNATURE)
        assert len(raw) > 5_000
        width, height = ImageReader(str(png_path)).getSize()
        assert (width, height) == (1500, 720)  # figsize=(10, 4.8) @ dpi=150

        # Empty slices fallback
        empty_png = gen.plot_pareto(
            slices=[],
            output_dir=tmp_path,
            slug="pareto_empty",
            metric_name="Empty Slices Metric",
        )
        assert empty_png.exists()
        assert empty_png.read_bytes().startswith(PNG_SIGNATURE)


class TestFullPostMortemFormats:
    def test_markdown_html_and_pdf_generation(self, tmp_path: Path):
        df, peak_event = _make_detection_df()
        slices = _make_slices(count=10)
        provenance = {
            "data_source": "./data/kpi_metrics.db",
            "min_sample_size": 100,
            "generated_at_utc": "2026-11-26 12:05:00 UTC",
            "executed_queries": [
                {
                    "label": "Stage 2 Dimensional Attribution (region)",
                    "sql": "SELECT dimension_value, SUM(kpi_value) FROM kpi_raw_events WHERE metric_id = ? GROUP BY dimension_value HAVING SUM(volume) >= ?",
                    "params": ("checkout_rate", 100),
                }
            ],
        }

        gen = PostMortemGenerator()
        artifacts = gen.generate_post_mortem(
            incident_data=peak_event,
            detection_df=df,
            slices=slices,
            output_dir=tmp_path,
            slug="checkout_incident_01",
            provenance=provenance,
        )

        assert isinstance(artifacts, PostMortemArtifacts)
        assert artifacts.timeseries_chart_path.exists()
        assert artifacts.pareto_chart_path.exists()
        assert artifacts.markdown_path.exists()
        assert artifacts.html_path.exists()
        assert artifacts.pdf_path.exists()

        # Verify Markdown 6-section grounded content
        md = artifacts.markdown_path.read_text(encoding="utf-8")
        for heading in [
            "## 1. Incident Header",
            "## 2. Executive Summary",
            "## 3. Statistical Proof & Baselines",
            "## 4. Root Cause Analysis",
            "## 5. Causal Attribution & Prioritized Action Items",
            "## 6. Query & Data Provenance Appendix",
        ]:
            assert heading in md
        assert "Not quantified (telemetry-only)" in md
        assert "seg_9" in md  # highest weight slice
        assert "checkout_incident_01_timeseries.png" in md
        assert "checkout_incident_01_pareto.png" in md

        # Verify HTML standalone structure and embedded base64 PNGs
        html = artifacts.html_path.read_text(encoding="utf-8")
        assert "<!DOCTYPE html>" in html
        assert "data:image/png;base64," in html
        assert "Executive Summary" in html
        assert "Root Cause Analysis" in html
        assert "Query &amp; Data Provenance Appendix" in html
        assert "Not quantified (telemetry-only)" in html
        assert "seg_9" in html

        # Verify PDF header and non-empty body
        pdf_bytes = artifacts.pdf_path.read_bytes()
        assert pdf_bytes.startswith(b"%PDF-")
        assert b"%%EOF" in pdf_bytes[-1024:]
        assert len(pdf_bytes) > 10_000

    def test_backward_compatible_generate_markdown_summary(self):
        gen = PostMortemGenerator()
        md = gen.generate_markdown_summary(
            {
                "metric_name": "web_request_volume",
                "severity": "MAJOR",
                "timestamp": "2026-11-26 12:00:00",
                "z_score": 3.85,
                "summary": "Traffic surge observed across desktop clients.",
            }
        )
        assert "web_request_volume" in md
        assert "MAJOR" in md
        assert "3.85" in md
        assert "Traffic surge observed across desktop clients." in md

    def test_empty_slices_reports_render_cleanly(self, tmp_path: Path):
        df, peak_event = _make_detection_df()
        gen = PostMortemGenerator()
        artifacts = gen.generate_post_mortem(
            incident_data=peak_event,
            detection_df=df,
            slices=[],
            output_dir=tmp_path,
            slug="no_slices_incident",
        )
        html = artifacts.html_path.read_text(encoding="utf-8")
        md = artifacts.markdown_path.read_text(encoding="utf-8")
        pdf_bytes = artifacts.pdf_path.read_bytes()
        assert "minimum sample-size" in html
        assert "minimum sample-size" in md
        assert pdf_bytes.startswith(b"%PDF-")

    def test_integration_with_real_db_phase2_and_phase3(self, tmp_path: Path):
        if not REAL_DB_PATH.exists():
            pytest.skip("Real KPI SQLite DB not available")

        with sqlite3.connect(REAL_DB_PATH) as conn:
            fin_df = pd.read_sql_query(
                "SELECT timestamp, kpi_value, volume FROM kpi_stream "
                "WHERE metric_id = 'financial_trade_volume' ORDER BY timestamp ASC",
                conn,
            )

        series = pd.Series(
            fin_df["kpi_value"].to_numpy(dtype=np.float64),
            index=pd.Index(fin_df["timestamp"], name="timestamp"),
        )
        volumes = pd.Series(fin_df["volume"].to_numpy(dtype=np.float64), index=series.index)

        detector = AnomalyDetector(z_threshold=2.5, seasonal_periods=24, min_sample_size=100)
        det_df = detector.fit_and_detect(series, volumes=volumes)
        events = detector.extract_events(det_df, metric_name="financial_trade_volume")
        peak_event = max(events, key=lambda e: abs(e.z_score))

        engine = DrillDownEngine(
            primary_dimensions=["asset_symbol", "asset_category", "quote_currency"],
            db_path=str(REAL_DB_PATH),
        )
        investigation = engine.investigate_with_localization(
            metric_id="financial_trade_volume",
            incident_timestamp=peak_event.timestamp,
            top_k=10,
        )

        gen = PostMortemGenerator()
        artifacts = gen.generate_post_mortem(
            incident_data={
                "metric_id": "financial_trade_volume",
                "metric_name": "Financial Trade Volume",
                "domain": "capital_markets",
                "severity": peak_event.severity,
                "timestamp": peak_event.timestamp,
                "actual_value": peak_event.actual_value,
                "expected_value": peak_event.expected_value,
                "peak_z_score": abs(peak_event.z_score),
            },
            detection_df=det_df,
            slices=investigation.slices,
            localization=investigation.localization,
            output_dir=tmp_path,
            slug="financial_trade_real_db",
        )
        assert artifacts.html_path.exists()
        assert artifacts.pdf_path.exists()
        assert artifacts.pdf_path.read_bytes().startswith(b"%PDF-")


class TestSecurityXSSAndPathSafety:
    def test_xss_payload_escaped_in_html_and_safe_in_pdf(self, tmp_path: Path):
        df, _ = _make_detection_df(n=30)
        xss_payload = "<script>alert(1)</script>"
        dollar_xss = "<img src=x onerror=alert(1)> $100 & 50%"

        malicious_slice = DimensionVarianceSlice(
            dimension_name="region",
            dimension_value=xss_payload,
            expected_kpi=100.0,
            actual_kpi=40.0,
            delta=-60.0,
            volume=1200,
            variance_contribution_score=1.0,
        )
        provenance = {
            "data_source": "./data/kpi_metrics.db",
            "min_sample_size": 100,
            "generated_at_utc": "2026-11-26 12:00:00 UTC",
            "executed_queries": [
                {
                    "label": f"Query {xss_payload}",
                    "sql": f"SELECT * FROM kpi_raw_events WHERE note = '{xss_payload}'",
                    "params": (xss_payload,),
                }
            ],
        }

        gen = PostMortemGenerator()
        artifacts = gen.generate_post_mortem(
            incident_data={
                "metric_id": "checkout_rate",
                "metric_name": f"Checkout {xss_payload}",
                "domain": dollar_xss,
                "severity": "CRITICAL",
                "timestamp": "2026-11-26 12:00:00",
                "actual_value": 40.0,
                "expected_value": 100.0,
                "peak_z_score": 6.2,
            },
            detection_df=df,
            slices=[malicious_slice],
            output_dir=tmp_path,
            slug="xss_escape_check",
            provenance=provenance,
            business_impact_note=f"Telemetry impact {xss_payload}",
        )

        html = artifacts.html_path.read_text(encoding="utf-8")
        assert "<script>alert(1)</script>" not in html
        assert "<img src=x onerror=alert(1)>" not in html
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
        assert "&lt;img src=x onerror=alert(1)&gt;" in html
        assert artifacts.pdf_path.read_bytes().startswith(b"%PDF-")

    @pytest.mark.parametrize(
        "bad_slug",
        [
            "../evil",
            "..\\evil",
            "a/../b",
            "subdir/report",
            "subdir\\report",
            "foo..bar",
            ".hidden",
            "bad\x00slug",
            "C:drive",
            "",
            "   ",
        ],
    )
    def test_path_traversal_and_invalid_slug_rejected(self, tmp_path: Path, bad_slug: str):
        gen = PostMortemGenerator()
        df, peak_event = _make_detection_df(n=24)

        with pytest.raises(ValueError):
            gen.sanitize_slug(bad_slug)

        with pytest.raises(ValueError):
            gen.resolve_output_path(tmp_path, f"{bad_slug}.html")

        with pytest.raises(ValueError):
            gen.plot_timeseries(df, tmp_path, bad_slug)

        with pytest.raises(ValueError):
            gen.plot_pareto([], tmp_path, bad_slug)

        with pytest.raises(ValueError):
            gen.generate_post_mortem(
                incident_data=peak_event,
                detection_df=df,
                slices=[],
                output_dir=tmp_path,
                slug=bad_slug,
            )
