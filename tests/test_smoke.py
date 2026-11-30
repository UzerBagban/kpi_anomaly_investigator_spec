"""Smoke test for core modules and scaffolding."""
import pandas as pd
from src.config import config
from src.detection import AnomalyDetector
from src.investigation import DrillDownEngine
from src.reporting import PostMortemGenerator
from src.orchestration import IncidentCoordinator

def test_imports_and_config():
    assert config.detection.z_threshold == 2.5
    assert config.db_dialect == "sqlite"
    assert len(config.investigation.primary_dimensions) > 0

def test_anomaly_detector_stub():
    detector = AnomalyDetector(z_threshold=2.5, seasonal_periods=5)
    data = pd.Series([10.0, 10.2, 9.8, 10.1, 10.0, 25.0])
    result = detector.fit_and_detect(data)
    assert "is_anomaly" in result.columns
    assert result["is_anomaly"].iloc[-1] == True  # The value 25.0 should trigger an anomaly

def test_drilldown_query_generation():
    engine = DrillDownEngine(primary_dimensions=["region", "payment_gateway"])
    query, params = engine.generate_slicing_query("web_request_volume", "region", "2026-11-26 12:00:00")
    assert "kpi_raw_events" in query
    assert "web_request_volume" in params
    assert "region" in params

    try:
        engine.generate_slicing_query("web_request_volume", "region; DROP TABLE kpi_raw_events", "2026-11-26 12:00:00")
        assert False, "Expected ValueError for disallowed dimension"
    except ValueError:
        pass

def test_coordinator():
    coord = IncidentCoordinator()
    res = coord.process_incident("checkout_rate", {"val": 5.0})
    assert res["status"] == "INCIDENT_TRIAGED"

if __name__ == "__main__":
    test_imports_and_config()
    test_anomaly_detector_stub()
    test_drilldown_query_generation()
    test_coordinator()
    print("All smoke tests passed successfully!")
