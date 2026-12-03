"""Unit and integration tests for Phase 3 safe parallel SQL drill-down."""
from __future__ import annotations

from pathlib import Path
import sqlite3
import pytest

from src.investigation import (
    DimensionVarianceSlice,
    DrillDownEngine,
    InvestigationResult,
    QueryTimeoutError,
    TemporalLocalizationResult,
)

REAL_DB_PATH = str(Path(__file__).resolve().parents[1] / "data" / "kpi_metrics.db")


def _create_synthetic_db(db_file: Path) -> str:
    """Creates a local SQLite DB with controlled baseline, anomaly, and low-volume slices."""
    conn = sqlite3.connect(db_file)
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

    # Historical same-hour baseline (2026-11-24 12:00:00) and prior hour (2026-11-25 11:00:00)
    baseline_timestamps = ["2026-11-24 12:00:00", "2026-11-25 11:00:00"]
    for ts in baseline_timestamps:
        cur.execute(
            "INSERT INTO kpi_stream (timestamp, metric_id, metric_name, domain, kpi_value, volume) VALUES (?, ?, ?, ?, ?, ?)",
            (ts, "checkout_rate", "Checkout Conversion", "commerce", 100.0, 2000),
        )
        cur.executemany(
            """
            INSERT INTO kpi_raw_events (
                timestamp, metric_id, domain, kpi_value, volume,
                dimension_1_name, dimension_1_value,
                dimension_2_name, dimension_2_value,
                dimension_3_name, dimension_3_value
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (ts, "checkout_rate", "commerce", 100.0, 1000, "region", "EMEA", "payment_gateway", "Adyen", "client_os", "iOS"),
                (ts, "checkout_rate", "commerce", 100.0, 1000, "region", "NA", "payment_gateway", "Stripe", "client_os", "Android"),
                (ts, "checkout_rate", "commerce", 100.0, 50, "region", "TINY_NOISE", "payment_gateway", "Adyen", "client_os", "Linux"),
            ],
        )

    # Incident hour (2026-11-25 12:00:00): EMEA drops sharply by 40 (vol=1000 => impact=40000),
    # NA changes slightly by 2 (vol=1000 => impact=2000),
    # TINY_NOISE spikes by 500 (vol=50 < 100 => MUST be filtered out!).
    incident_ts = "2026-11-25 12:00:00"
    cur.execute(
        "INSERT INTO kpi_stream (timestamp, metric_id, metric_name, domain, kpi_value, volume) VALUES (?, ?, ?, ?, ?, ?)",
        (incident_ts, "checkout_rate", "Checkout Conversion", "commerce", 81.0, 2050),
    )
    cur.executemany(
        """
        INSERT INTO kpi_raw_events (
            timestamp, metric_id, domain, kpi_value, volume,
            dimension_1_name, dimension_1_value,
            dimension_2_name, dimension_2_value,
            dimension_3_name, dimension_3_value
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (incident_ts, "checkout_rate", "commerce", 60.0, 1000, "region", "EMEA", "payment_gateway", "Adyen", "client_os", "iOS"),
            (incident_ts, "checkout_rate", "commerce", 98.0, 1000, "region", "NA", "payment_gateway", "Stripe", "client_os", "Android"),
            (incident_ts, "checkout_rate", "commerce", 600.0, 50, "region", "TINY_NOISE", "payment_gateway", "Adyen", "client_os", "Linux"),
        ],
    )
    conn.commit()
    conn.close()
    return str(db_file)


class TestStage1AndStage2RealDB:
    def test_stage1_temporal_localization_real_db(self):
        engine = DrillDownEngine(
            primary_dimensions=["region", "device_type", "traffic_type"],
            db_path=REAL_DB_PATH,
        )
        loc = engine.localize_temporal_window(
            metric_id="web_request_volume",
            incident_timestamp="2026-11-25 12:00:00",
            lookback_hours=24,
        )
        assert isinstance(loc, TemporalLocalizationResult)
        assert loc.metric_id == "web_request_volume"
        assert len(loc.buckets) == 25
        assert loc.buckets[0].time_bucket >= loc.buckets[-1].time_bucket
        assert loc.baseline_mean > 0
        assert loc.baseline_stddev > 0
        assert loc.incident_kpi is not None and loc.incident_kpi > 0
        assert loc.incident_volume > 0
        assert loc.peak_deviation_timestamp is not None
        assert loc.peak_z_score >= 0.0

    def test_stage2_parallel_dimensional_slicing_web_traffic(self):
        engine = DrillDownEngine(
            primary_dimensions=["region", "device_type", "traffic_type"],
            db_path=REAL_DB_PATH,
            max_workers=3,
        )
        result = engine.investigate_with_localization(
            metric_id="web_request_volume",
            incident_timestamp="2026-11-25 12:00:00",
            lookback_hours=24,
            top_k=20,
        )
        assert isinstance(result, InvestigationResult)
        assert len(result.slices) == 10  # 5 regions + 3 device_types + 2 traffic_types
        assert all(isinstance(s, DimensionVarianceSlice) for s in result.slices)
        assert all(s.volume >= 100 for s in result.slices)

        # Verify scores are ranked descending and sum to 1.0 across all slices
        scores = [s.variance_contribution_score for s in result.slices]
        assert scores == sorted(scores, reverse=True)
        assert sum(scores) == pytest.approx(1.0, rel=1e-6)

        dims_seen = {s.dimension_name for s in result.slices}
        assert dims_seen == {"region", "device_type", "traffic_type"}

    def test_stage2_parallel_slicing_financial_metrics_and_pruning(self):
        engine = DrillDownEngine(
            primary_dimensions=["asset_symbol", "asset_category", "quote_currency"],
            db_path=REAL_DB_PATH,
            max_drilldown_dimensions=2,
        )
        slices = engine.investigate(
            metric_id="financial_trade_volume",
            incident_timestamp="2026-11-26 12:00:00",
            top_k=20,
        )
        assert len(slices) > 0
        # Pruning restricts evaluation to the first 2 primary dimensions
        assert {s.dimension_name for s in slices} <= {"asset_symbol", "asset_category"}
        assert "quote_currency" not in {s.dimension_name for s in slices}
        assert sum(s.variance_contribution_score for s in slices) == pytest.approx(1.0, rel=1e-6)

    def test_aggregation_parity_with_kpi_stream_real_db(self):
        engine = DrillDownEngine(
            primary_dimensions=["region"],
            db_path=REAL_DB_PATH,
        )
        res = engine.investigate_with_localization(
            metric_id="web_request_volume",
            incident_timestamp="2026-11-25 12:00:00",
            lookback_hours=24,
            top_k=10,
        )
        assert res.localization.incident_kpi is not None
        total_slice_kpi = sum(s.actual_kpi for s in res.slices)
        assert total_slice_kpi == pytest.approx(res.localization.incident_kpi, rel=1e-6)

    def test_cardinality_one_dimension_real_db(self):
        engine = DrillDownEngine(
            primary_dimensions=["quote_currency"],
            db_path=REAL_DB_PATH,
        )
        slices = engine.investigate(
            metric_id="financial_trade_volume",
            incident_timestamp="2026-11-26 12:00:00",
            top_k=10,
        )
        assert len(slices) == 1
        assert slices[0].dimension_name == "quote_currency"
        assert slices[0].dimension_value == "USDT"
        assert slices[0].variance_contribution_score == pytest.approx(1.0)


class TestVarianceScoringAndSampleFiltering:
    def test_weighted_variance_scoring_and_ranking(self, tmp_path: Path):
        db_path = _create_synthetic_db(tmp_path / "synthetic.db")
        engine = DrillDownEngine(
            primary_dimensions=["region"],
            db_path=db_path,
        )
        slices = engine.investigate(
            metric_id="checkout_rate",
            incident_timestamp="2026-11-25 12:00:00",
            top_k=10,
        )
        assert [s.dimension_value for s in slices] == ["EMEA", "NA"]
        emea, na = slices
        assert emea.expected_kpi == pytest.approx(100.0)
        assert emea.actual_kpi == pytest.approx(60.0)
        assert emea.delta == pytest.approx(-40.0)
        assert emea.volume == 1000

        # EMEA impact = 40 * 1000 = 40000; NA impact = 2 * 1000 = 2000; total = 42000
        assert emea.variance_contribution_score == pytest.approx(40000 / 42000, rel=1e-6)
        assert na.variance_contribution_score == pytest.approx(2000 / 42000, rel=1e-6)
        assert emea.variance_contribution_score + na.variance_contribution_score == pytest.approx(1.0)

    def test_min_sample_size_100_filtering(self, tmp_path: Path):
        db_path = _create_synthetic_db(tmp_path / "synthetic_filter.db")
        engine = DrillDownEngine(
            primary_dimensions=["region", "client_os"],
            db_path=db_path,
        )
        # TINY_NOISE (region) and Linux (client_os) each have volume=50 and huge delta=500,
        # so they MUST be suppressed by HAVING SUM(volume) >= 100.
        slices = engine.investigate(
            metric_id="checkout_rate",
            incident_timestamp="2026-11-25 12:00:00",
            top_k=20,
        )
        values = {(s.dimension_name, s.dimension_value) for s in slices}
        assert ("region", "TINY_NOISE") not in values
        assert ("client_os", "Linux") not in values
        assert all(s.volume >= 100 for s in slices)

    def test_min_sample_size_below_100_rejected(self, tmp_path: Path):
        db_path = _create_synthetic_db(tmp_path / "synthetic_floor.db")
        with pytest.raises(ValueError, match="100"):
            DrillDownEngine(primary_dimensions=["region"], db_path=db_path, min_sample_size=50)

        engine = DrillDownEngine(primary_dimensions=["region"], db_path=db_path)
        with pytest.raises(ValueError, match="100"):
            engine.investigate("checkout_rate", "2026-11-25 12:00:00", min_sample_size=99)

    def test_zero_denominator_and_missing_baseline_guards(self, tmp_path: Path):
        db_file = tmp_path / "zero_guard.db"
        conn = sqlite3.connect(db_file)
        cur = conn.cursor()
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
        # Baseline == actual (delta = 0) AND a brand-new slice with no historical rows.
        cur.executemany(
            """
            INSERT INTO kpi_raw_events (
                timestamp, metric_id, domain, kpi_value, volume,
                dimension_1_name, dimension_1_value,
                dimension_2_name, dimension_2_value,
                dimension_3_name, dimension_3_value
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                ("2026-11-24 12:00:00", "checkout_rate", "commerce", 50.0, 200, "region", "EMEA", None, None, None, None),
                ("2026-11-25 12:00:00", "checkout_rate", "commerce", 50.0, 200, "region", "EMEA", None, None, None, None),
                ("2026-11-25 12:00:00", "checkout_rate", "commerce", 75.0, 150, "region", "NEW_REGION", None, None, None, None),
            ],
        )
        conn.commit()
        conn.close()

        engine = DrillDownEngine(primary_dimensions=["region"], db_path=str(db_file))
        slices = engine.investigate("checkout_rate", "2026-11-25 12:00:00", top_k=10)
        assert len(slices) == 2
        assert all(s.delta == 0.0 for s in slices)
        assert all(s.variance_contribution_score == 0.0 for s in slices)

        # Empty result when no slices pass HAVING SUM(volume) >= 100
        empty_slices = engine.investigate("checkout_rate", "2026-11-25 12:00:00", min_sample_size=500)
        assert empty_slices == []


class TestReadOnlyAndTimeoutEnforcement:
    def test_readonly_connection_blocks_writes(self):
        engine = DrillDownEngine(
            primary_dimensions=["region"],
            db_path=REAL_DB_PATH,
        )
        conn = engine.open_readonly_connection()
        try:
            assert conn.execute("PRAGMA query_only;").fetchone()[0] == 1
            with pytest.raises(sqlite3.OperationalError):
                conn.execute(
                    "INSERT INTO kpi_raw_events (timestamp, metric_id, domain, kpi_value, volume) "
                    "VALUES ('2026-11-25 00:00:00', 'x', 'y', 1.0, 1)"
                )
            with pytest.raises(sqlite3.OperationalError):
                conn.execute("DELETE FROM kpi_raw_events WHERE id = -1")
            with pytest.raises(sqlite3.OperationalError):
                conn.execute("DROP TABLE kpi_raw_events")
        finally:
            conn.close()

    def test_execute_readonly_query_rejects_dml(self):
        engine = DrillDownEngine(primary_dimensions=["region"], db_path=REAL_DB_PATH)
        for bad_sql in [
            "DELETE FROM kpi_raw_events",
            "UPDATE kpi_raw_events SET volume = 0",
            "INSERT INTO kpi_raw_events VALUES (1, 'a', 'b', 'c', 1.0, 1, NULL, NULL, NULL, NULL, NULL, NULL)",
            "DROP TABLE kpi_stream",
            "PRAGMA writable_schema = ON",
        ]:
            with pytest.raises(ValueError):
                engine.execute_readonly_query(bad_sql)

    def test_non_readonly_uri_rejected(self):
        engine = DrillDownEngine(
            primary_dimensions=["region"],
            db_path=f"file:{REAL_DB_PATH}?mode=rw",
        )
        with pytest.raises(ValueError, match="Read-only"):
            engine.open_readonly_connection()

    def test_statement_timeout_enforcement(self):
        engine = DrillDownEngine(
            primary_dimensions=["region"],
            db_path=REAL_DB_PATH,
            statement_timeout_seconds=0.001,
        )
        heavy_sql = """
        WITH RECURSIVE cnt(x) AS (
            SELECT 1
            UNION ALL
            SELECT x + 1 FROM cnt WHERE x < 10000000
        )
        SELECT COUNT(*) FROM cnt;
        """
        with pytest.raises(QueryTimeoutError):
            engine.execute_readonly_query(heavy_sql)


class TestSQLInjectionRejection:
    @pytest.mark.parametrize(
        "bad_dim",
        [
            "region; DROP TABLE kpi_raw_events; --",
            "region' OR '1'='1",
            "dimension_1_value",
            "non_allowlisted_col",
            "region /* comment */",
            "",
        ],
    )
    def test_rejects_malicious_or_non_allowlisted_dimension(self, bad_dim: str):
        engine = DrillDownEngine(
            primary_dimensions=["region", "device_type"],
            db_path=REAL_DB_PATH,
        )
        with pytest.raises(ValueError):
            engine.generate_slicing_query("web_request_volume", bad_dim, "2026-11-25 12:00:00")
        with pytest.raises(ValueError):
            engine.slice_dimension("web_request_volume", bad_dim, "2026-11-25 12:00:00")
        with pytest.raises(ValueError):
            engine.investigate("web_request_volume", "2026-11-25 12:00:00", dimensions=[bad_dim])

    def test_rejects_malicious_constructor_dimension(self):
        with pytest.raises(ValueError):
            DrillDownEngine(primary_dimensions=["region; DROP TABLE kpi_raw_events"])

    @pytest.mark.parametrize(
        "bad_metric",
        [
            "web_request_volume'; DROP TABLE kpi_raw_events; --",
            "web_request_volume OR 1=1",
            "metric with spaces",
            "",
        ],
    )
    def test_rejects_malicious_metric_id(self, bad_metric: str):
        engine = DrillDownEngine(
            primary_dimensions=["region"],
            db_path=REAL_DB_PATH,
        )
        with pytest.raises(ValueError):
            engine.generate_slicing_query(bad_metric, "region", "2026-11-25 12:00:00")
        with pytest.raises(ValueError):
            engine.localize_temporal_window(bad_metric, "2026-11-25 12:00:00")
        with pytest.raises(ValueError):
            engine.investigate(bad_metric, "2026-11-25 12:00:00")

    @pytest.mark.parametrize(
        "bad_ts",
        [
            "2026-11-25 12:00:00' OR '1'='1",
            "2026-11-25; DROP TABLE kpi_raw_events;",
            "not-a-timestamp",
            "",
        ],
    )
    def test_rejects_malicious_timestamp(self, bad_ts: str):
        engine = DrillDownEngine(primary_dimensions=["region"], db_path=REAL_DB_PATH)
        with pytest.raises(ValueError):
            engine.generate_slicing_query("web_request_volume", "region", bad_ts)
        with pytest.raises(ValueError):
            engine.investigate("web_request_volume", bad_ts)

    def test_rejects_malicious_filter_keys_and_parameterizes_filter_values(self):
        engine = DrillDownEngine(
            primary_dimensions=["region", "device_type"],
            db_path=REAL_DB_PATH,
        )
        with pytest.raises(ValueError):
            engine.investigate(
                "web_request_volume",
                "2026-11-25 12:00:00",
                filters={"region; DROP TABLE kpi_raw_events": "Asia_Pacific"},
            )
        with pytest.raises(ValueError):
            engine.investigate(
                "web_request_volume",
                "2026-11-25 12:00:00",
                filters={"traffic_type": "user"},  # not in engine's primary_dimensions allowlist
            )

        # SQL injection payload in filter value is safely parameterized and matches zero rows.
        slices = engine.investigate(
            "web_request_volume",
            "2026-11-25 12:00:00",
            dimensions=["device_type"],
            filters={"region": "Asia_Pacific' OR '1'='1"},
        )
        assert slices == []

        # Legitimate filter works cleanly via bound parameters.
        filtered = engine.investigate(
            "web_request_volume",
            "2026-11-25 12:00:00",
            dimensions=["device_type"],
            filters={"region": "Asia_Pacific"},
        )
        assert len(filtered) > 0
        assert all(s.dimension_name == "device_type" for s in filtered)
