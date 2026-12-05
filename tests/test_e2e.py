"""End-to-end integration tests for Phase 5 orchestration and CLI entrypoint."""
from __future__ import annotations

import json
import logging
from pathlib import Path
import sqlite3
import subprocess
import sys

import numpy as np
import pytest

from src.detection import AnomalyEvent
from src.investigation import DimensionVarianceSlice
from src.orchestration import IncidentCoordinator

REPO_ROOT = Path(__file__).resolve().parents[1]
REAL_DB_PATH = REPO_ROOT / "data" / "kpi_metrics.db"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _create_clean_sqlite_db(db_path: Path, metric_id: str = "clean_checkout_rate", periods: int = 72) -> str:
    """Creates a clean periodic hourly SQLite database that triggers zero anomalies."""
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE kpi_stream (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            metric_id TEXT NOT NULL,
            metric_name TEXT NOT NULL,
            domain TEXT NOT NULL,
            kpi_value REAL NOT NULL,
            volume INTEGER NOT NULL,
            UNIQUE(timestamp, metric_id)
        );
        """
    )
    cur.execute(
        """
        CREATE TABLE kpi_raw_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            metric_id TEXT NOT NULL,
            domain TEXT NOT NULL,
            kpi_value REAL NOT NULL,
            volume INTEGER NOT NULL,
            dimension_1_name TEXT,
            dimension_1_value TEXT,
            dimension_2_name TEXT,
            dimension_2_value TEXT,
            dimension_3_name TEXT,
            dimension_3_value TEXT
        );
        """
    )

    base_ts = np.datetime64("2026-11-20T00:00:00")
    for hour in range(periods):
        ts_str = str(base_ts + np.timedelta64(hour, "h")).replace("T", " ")
        val = 1000.0
        cur.execute(
            "INSERT INTO kpi_stream (timestamp, metric_id, metric_name, domain, kpi_value, volume) VALUES (?, ?, ?, ?, ?, ?)",
            (ts_str, metric_id, "Clean Checkout Rate", "commerce", val, 2000),
        )
        cur.execute(
            """
            INSERT INTO kpi_raw_events (
                timestamp, metric_id, domain, kpi_value, volume,
                dimension_1_name, dimension_1_value
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (ts_str, metric_id, "commerce", val, 2000, "region", "EMEA"),
        )
    conn.commit()
    conn.close()
    return str(db_path)


class TestCoordinatorEndToEnd:
    @pytest.mark.parametrize(
        ("metric_id", "expected_dims"),
        [
            ("web_request_volume", ["region", "device_type", "traffic_type"]),
            ("financial_trade_volume", ["asset_symbol", "asset_category", "quote_currency"]),
        ],
    )
    def test_e2e_real_db_pipeline_and_artifacts(
        self,
        tmp_path: Path,
        caplog: pytest.LogCaptureFixture,
        metric_id: str,
        expected_dims: list[str],
    ):
        if not REAL_DB_PATH.exists():
            pytest.skip("Real KPI SQLite DB not available")

        caplog.set_level(logging.INFO, logger="src.orchestration.coordinator")
        coord = IncidentCoordinator(db_path=str(REAL_DB_PATH), output_dir=tmp_path)
        result = coord.investigate_metric(metric_id=metric_id, output_dir=tmp_path, top_k=20)

        assert result["status"] == "INCIDENT_INVESTIGATED"
        assert result["metric_id"] == metric_id
        assert result["observations"] >= 168
        assert result["anomaly_count"] > 0
        assert result["duration_seconds"] < 30.0  # Well within <5m detection / <10m report SLA

        peak = result["peak_event"]
        assert isinstance(peak, AnomalyEvent)
        assert peak.is_anomaly is True
        assert abs(peak.z_score) > 2.5

        assert result["dimensions"] == expected_dims
        slices = result["slices"]
        assert len(slices) > 0
        assert all(isinstance(s, DimensionVarianceSlice) for s in slices)
        assert all(s.volume >= 100 for s in slices)
        assert {s.dimension_name for s in slices} <= set(expected_dims)
        scores = [s.variance_contribution_score for s in slices]
        assert scores == sorted(scores, reverse=True)
        assert sum(scores) == pytest.approx(1.0, rel=1e-6)

        artifacts = result["artifacts"]
        md_path = Path(artifacts["markdown"])
        html_path = Path(artifacts["html"])
        pdf_path = Path(artifacts["pdf"])
        ts_png = Path(artifacts["timeseries_chart"])
        pareto_png = Path(artifacts["pareto_chart"])
        audit_path = Path(artifacts["audit_log"])

        for p in (md_path, html_path, pdf_path, ts_png, pareto_png, audit_path):
            assert p.exists() and p.stat().st_size > 0

        md_text = md_path.read_text(encoding="utf-8")
        for heading in (
            "## 1. Incident Header",
            "## 2. Executive Summary",
            "## 3. Statistical Proof & Baselines",
            "## 4. Root Cause Analysis",
            "## 5. Causal Attribution & Prioritized Action Items",
            "## 6. Query & Data Provenance Appendix",
        ):
            assert heading in md_text
        assert metric_id in md_text

        html_text = html_path.read_text(encoding="utf-8")
        assert "<!DOCTYPE html>" in html_text
        assert "<script" not in html_text.lower()
        assert "data:image/png;base64," in html_text

        pdf_bytes = pdf_path.read_bytes()
        assert pdf_bytes.startswith(b"%PDF-")
        assert b"%%EOF" in pdf_bytes[-1024:]

        assert ts_png.read_bytes().startswith(PNG_SIGNATURE)
        assert pareto_png.read_bytes().startswith(PNG_SIGNATURE)

        audit = result["audit_log"]
        assert audit["status"] == "INCIDENT_INVESTIGATED"
        assert audit["metric_id"] == metric_id
        assert audit["detection"]["anomaly_count"] == result["anomaly_count"]
        assert audit["detection"]["peak_event"]["timestamp"] == peak.timestamp
        assert len(audit["queries"]) >= 3
        assert all("sql" in q and "params" in q for q in audit["queries"])
        assert json.loads(audit_path.read_text(encoding="utf-8"))["run_id"] == audit["run_id"]
        assert any("AUDIT " in rec.message for rec in caplog.records)

    def test_backward_compatibility_process_incident(self):
        coord = IncidentCoordinator()
        res = coord.process_incident("checkout_rate", {"val": 5.0})
        assert res["status"] == "INCIDENT_TRIAGED"
        assert res["metric_name"] == "checkout_rate"
        assert res["drill_down_ready"] is True

    def test_subset_formats_and_explicit_dimensions(self, tmp_path: Path):
        if not REAL_DB_PATH.exists():
            pytest.skip("Real KPI SQLite DB not available")

        coord = IncidentCoordinator(db_path=str(REAL_DB_PATH), output_dir=tmp_path)
        result = coord.investigate_metric(
            metric_id="web_request_volume",
            output_dir=tmp_path,
            formats=["md"],
            dimensions=["region", "device_type"],
            slug="custom_web_report",
        )
        assert result["slug"] == "custom_web_report"
        assert result["dimensions"] == ["region", "device_type"]
        assert "markdown" in result["artifacts"]
        assert "html" not in result["artifacts"]
        assert "pdf" not in result["artifacts"]
        assert Path(result["artifacts"]["markdown"]).exists()
        assert not (tmp_path / "custom_web_report.html").exists()
        assert not (tmp_path / "custom_web_report.pdf").exists()

    def test_no_anomaly_clean_series_handling(self, tmp_path: Path):
        db_file = _create_clean_sqlite_db(tmp_path / "clean.db")
        coord = IncidentCoordinator(db_path=db_file, output_dir=tmp_path)
        audit_out = tmp_path / "clean_audit.json"
        result = coord.investigate_metric(
            metric_id="clean_checkout_rate",
            output_dir=tmp_path,
            audit_log_path=audit_out,
        )
        assert result["status"] == "NO_ANOMALY"
        assert result["observations"] == 72
        assert result["anomaly_count"] == 0
        assert result["peak_event"] is None
        assert result["slices"] == []
        assert result["artifacts"] == {}
        assert result["audit_log"]["status"] == "NO_ANOMALY"
        assert audit_out.exists()

    def test_invalid_inputs_rejected(self, tmp_path: Path):
        coord = IncidentCoordinator(db_path=str(REAL_DB_PATH), output_dir=tmp_path)

        with pytest.raises(ValueError):
            coord.investigate_metric("web_request_volume; DROP TABLE kpi_stream;", output_dir=tmp_path)

        with pytest.raises(ValueError, match="No telemetry found"):
            coord.investigate_metric("unknown_metric_xyz", output_dir=tmp_path)

        with pytest.raises(ValueError):
            coord.investigate_metric("web_request_volume", output_dir=tmp_path, slug="../escape")

        with pytest.raises(ValueError):
            coord.investigate_metric("web_request_volume", output_dir=tmp_path, formats=["docx"])

        with pytest.raises(ValueError):
            coord.investigate_metric("web_request_volume", output_dir=tmp_path, min_sample_size=50)

        with pytest.raises(ValueError):
            coord.investigate_metric("web_request_volume", output_dir=tmp_path, dimensions=["bad_dim"])


class TestCLIEntrypoint:
    def test_cli_web_request_volume_subprocess(self, tmp_path: Path):
        if not REAL_DB_PATH.exists():
            pytest.skip("Real KPI SQLite DB not available")

        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "src.main",
                "--metric",
                "web_request_volume",
                "--output-dir",
                str(tmp_path),
            ],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert proc.returncode == 0, f"stderr: {proc.stderr}"
        assert "Status: INCIDENT_INVESTIGATED" in proc.stdout
        assert list(tmp_path.glob("web_request_volume_*.md"))
        assert list(tmp_path.glob("web_request_volume_*.html"))
        assert list(tmp_path.glob("web_request_volume_*.pdf"))
        assert list(tmp_path.glob("web_request_volume_*_timeseries.png"))
        assert list(tmp_path.glob("web_request_volume_*_pareto.png"))
        assert list(tmp_path.glob("web_request_volume_*_audit.json"))

    def test_cli_json_and_format_options(self, tmp_path: Path):
        if not REAL_DB_PATH.exists():
            pytest.skip("Real KPI SQLite DB not available")

        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "src.main",
                "--metric",
                "financial_trade_volume",
                "--output-dir",
                str(tmp_path),
                "--formats",
                "md,html",
                "--seasonal",
                "add",
                "--z-threshold",
                "2.5",
                "--dimensions",
                "asset_symbol,asset_category",
                "--json",
            ],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert proc.returncode == 0, f"stderr: {proc.stderr}"
        payload = json.loads(proc.stdout)
        assert payload["status"] == "INCIDENT_INVESTIGATED"
        assert payload["metric_id"] == "financial_trade_volume"
        assert payload["dimensions"] == ["asset_symbol", "asset_category"]
        assert Path(payload["artifacts"]["markdown"]).exists()
        assert Path(payload["artifacts"]["html"]).exists()
        assert "pdf" not in payload["artifacts"]

    def test_cli_clean_series_no_anomaly(self, tmp_path: Path):
        db_file = _create_clean_sqlite_db(tmp_path / "clean_cli.db")
        out_dir = tmp_path / "out"
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "src.main",
                "--metric",
                "clean_checkout_rate",
                "--db-path",
                db_file,
                "--output-dir",
                str(out_dir),
                "--json",
            ],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert proc.returncode == 0, f"stderr: {proc.stderr}"
        payload = json.loads(proc.stdout)
        assert payload["status"] == "NO_ANOMALY"
        assert payload["anomaly_count"] == 0

    @pytest.mark.parametrize(
        "bad_args",
        [
            ["--metric", "web_request_volume; DROP TABLE kpi_stream;"],
            ["--metric", "nonexistent_metric_123"],
            ["--metric", "web_request_volume", "--output-dir", "../escape"],
            ["--metric", "web_request_volume", "--z-threshold", "-1.0"],
            ["--metric", "web_request_volume", "--formats", "exe"],
        ],
    )
    def test_cli_rejects_invalid_arguments_without_traceback(
        self, tmp_path: Path, bad_args: list[str]
    ):
        args = [sys.executable, "-m", "src.main", *bad_args]
        if "--output-dir" not in bad_args:
            args.extend(["--output-dir", str(tmp_path)])
        proc = subprocess.run(
            args,
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        assert proc.returncode != 0
        assert "Traceback (most recent call last)" not in proc.stderr
        assert "Traceback (most recent call last)" not in proc.stdout
        assert "Error:" in proc.stderr
