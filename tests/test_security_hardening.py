"""Regression tests for Low-severity security hardenings from Chunk 6 audit."""
from __future__ import annotations

import math
from pathlib import Path
import sqlite3
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from src.data.scraper import (
    _parse_wikimedia_hour,
    scrape_financial_telemetry,
    scrape_web_traffic_telemetry,
)
from src.detection import AnomalyEvent
from src.investigation import DimensionVarianceSlice, DrillDownEngine
from src.reporting import PostMortemGenerator


class TestDrillDownHardening:
    @pytest.mark.parametrize("bad_timeout", [float("nan"), float("inf"), float("-inf"), -1.0, 0.0, True])
    def test_rejects_non_finite_or_bool_timeout(self, bad_timeout):
        with pytest.raises(ValueError):
            DrillDownEngine(
                primary_dimensions=["region"],
                statement_timeout_seconds=bad_timeout,
            )

    def test_enforces_query_only_on_external_connection(self, tmp_path: Path):
        db_file = tmp_path / "ext_conn.db"
        conn = sqlite3.connect(db_file)
        conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT);")
        conn.execute("INSERT INTO items (name) VALUES ('ok');")
        conn.commit()

        engine = DrillDownEngine(primary_dimensions=["region"], db_path=str(db_file))
        rows = engine.execute_readonly_query("SELECT name FROM items;", conn=conn)
        assert [r[0] for r in rows] == ["ok"]

        pragma_val = conn.execute("PRAGMA query_only;").fetchone()[0]
        assert pragma_val == 1

        with pytest.raises(sqlite3.OperationalError):
            conn.execute("INSERT INTO items (name) VALUES ('blocked');")
        conn.close()


class TestMarkdownEscapingHardening:
    def test_markdown_table_cells_escape_pipes_and_newlines(self):
        gen = PostMortemGenerator()
        idx = pd.date_range("2026-11-25 00:00:00", periods=6, freq="h")
        det_df = pd.DataFrame(
            {
                "actual": [100.0, 100.0, 100.0, 100.0, 100.0, 40.0],
                "expected": [100.0] * 6,
                "upper_bound": [110.0] * 6,
                "lower_bound": [90.0] * 6,
                "z_score": [0.0, 0.0, 0.0, 0.0, 0.0, -6.0],
                "is_anomaly": [False, False, False, False, False, True],
            },
            index=idx,
        )
        event = AnomalyEvent(
            timestamp="2026-11-25 05:00:00",
            metric_name="checkout_rate",
            actual_value=40.0,
            expected_value=100.0,
            residual=-60.0,
            z_score=-6.0,
            is_anomaly=True,
            severity="CRITICAL",
        )
        malicious_slice = DimensionVarianceSlice(
            dimension_name="region",
            dimension_value="EMEA | injected\nrow",
            expected_kpi=100.0,
            actual_kpi=40.0,
            delta=-60.0,
            volume=500,
            variance_contribution_score=1.0,
        )
        ctx = gen.build_report_context(
            incident_data=event,
            detection_df=det_df,
            slices=[malicious_slice],
            action_items=[
                {
                    "priority": "P0 | urgent",
                    "owner": "SRE\nOnCall",
                    "action": "Inspect | gateway",
                    "evidence": "Delta\n-60%",
                }
            ],
        )
        md = gen.render_markdown(ctx)
        assert r"EMEA \| injected row" in md
        assert r"P0 \| urgent" in md
        assert r"SRE OnCall" in md
        assert r"Inspect \| gateway" in md


class TestScraperHardening:
    def test_parse_wikimedia_hour_validation(self):
        assert _parse_wikimedia_hour("2026110105") == "2026-11-01 05:00:00"
        assert _parse_wikimedia_hour("2026130105") is None
        assert _parse_wikimedia_hour("20261101") is None
        assert _parse_wikimedia_hour("bad_ts_val") is None
        assert _parse_wikimedia_hour(None) is None

    def test_scraper_rejects_invalid_bounds_and_disables_redirects(self):
        with pytest.raises(ValueError):
            scrape_web_traffic_telemetry(days_back=0)
        with pytest.raises(ValueError):
            scrape_financial_telemetry(hours_back=True)

        fake_web_resp = MagicMock(status=200)
        fake_web_resp.json.return_value = {
            "items": [
                {"timestamp": "2026110100", "views": 250},
                {"timestamp": "invalid_ts", "views": 100},
                {"timestamp": "2026110101", "views": -5},
            ]
        }
        with patch("src.data.scraper.Fetcher.get", return_value=fake_web_resp) as mock_get:
            rows = scrape_web_traffic_telemetry(days_back=1)
            assert len(rows) > 0
            assert all(r["volume"] == 250 for r in rows)
            _, kwargs = mock_get.call_args
            assert kwargs.get("follow_redirects") is False
            assert kwargs.get("verify") is True

        fake_fin_resp = MagicMock(status=200)
        fake_fin_resp.json.return_value = [
            [1700000000000, "0", "0", "0", "0", "10.5", 0, "5000.0", 42],
            [1700003600000, "0", "0", "0", "0", "-1.0", 0, "5000.0", 42],
            ["bad"],
        ]
        with patch("src.data.scraper.Fetcher.get", return_value=fake_fin_resp) as mock_get:
            rows = scrape_financial_telemetry(hours_back=1)
            assert len(rows) > 0
            assert all(math.isfinite(r["kpi_value"]) and r["volume"] == 42 for r in rows)
            _, kwargs = mock_get.call_args
            assert kwargs.get("follow_redirects") is False
            assert kwargs.get("verify") is True
