"""Reporting module for VP-ready incident post-mortems."""
from typing import Dict, Any

class PostMortemGenerator:
    """Renders executive reports in Markdown, HTML, and PDF."""
    def __init__(self, template_dir: str = "templates"):
        self.template_dir = template_dir

    def generate_markdown_summary(self, incident_data: Dict[str, Any]) -> str:
        return f"""# Incident Post-Mortem: {incident_data.get('metric_name', 'KPI')}
**Severity**: {incident_data.get('severity', 'CRITICAL')}
**Detection Time**: {incident_data.get('timestamp', 'N/A')}
**Anomaly Z-Score**: {incident_data.get('z_score', 0.0):.2f}

## Executive Summary
{incident_data.get('summary', 'Automated investigation completed.')}
"""
