"""Coordination Agent for incident lifecycle and agent dispatch."""
from typing import Dict, Any
from ..detection import AnomalyDetector
from ..investigation import DrillDownEngine
from ..reporting import PostMortemGenerator

class IncidentCoordinator:
    """Supervises end-to-end incident lifecycle from detection to post-mortem."""
    def __init__(self):
        self.detector = AnomalyDetector()
        self.investigator = DrillDownEngine(primary_dimensions=["region", "client_os", "payment_gateway"])
        self.reporter = PostMortemGenerator()

    def process_incident(self, metric_name: str, event_data: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "status": "INCIDENT_TRIAGED",
            "metric_name": metric_name,
            "drill_down_ready": True
        }
