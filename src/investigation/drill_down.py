"""Investigation module for multi-agent dimensional SQL drill-down."""
from dataclasses import dataclass
from typing import List, Tuple, Any

@dataclass
class DimensionVarianceSlice:
    dimension_name: str
    dimension_value: str
    expected_kpi: float
    actual_kpi: float
    delta: float
    volume: int
    variance_contribution_score: float

class DrillDownEngine:
    """Constructs and executes safe parallel dimensional drill-downs."""
    def __init__(self, primary_dimensions: List[str]):
        self.primary_dimensions = primary_dimensions

    def generate_slicing_query(
        self, metric_id: str, dimension: str, time_window: str
    ) -> Tuple[str, Tuple[Any, ...]]:
        """Builds a parameterized read-only dimensional aggregation query on kpi_raw_events."""
        if dimension not in self.primary_dimensions:
            raise ValueError(
                f"Unsupported dimension '{dimension}'. Allowed: {self.primary_dimensions}"
            )

        query = """
        SELECT
            CASE
                WHEN dimension_1_name = ? THEN dimension_1_value
                WHEN dimension_2_name = ? THEN dimension_2_value
                WHEN dimension_3_name = ? THEN dimension_3_value
            END AS dimension_value,
            SUM(volume) AS volume,
            AVG(kpi_value) AS actual_kpi
        FROM kpi_raw_events
        WHERE metric_id = ?
          AND timestamp >= ?
          AND (dimension_1_name = ? OR dimension_2_name = ? OR dimension_3_name = ?)
        GROUP BY dimension_value
        ORDER BY volume DESC;
        """
        params = (
            dimension,
            dimension,
            dimension,
            metric_id,
            time_window,
            dimension,
            dimension,
            dimension,
        )
        return query, params
