export interface HealthStatus {
  status: string
  db_path: string
  cache_backend: 'redis' | 'memory' | string
  redis_connected: boolean
  cache_ttl_seconds: number
  cached_keys: number
}

export interface MetricSummary {
  metric_id: string
  metric_name: string
  domain: string
  observations: number
  min_timestamp: string
  max_timestamp: string
  latest_value: number
  total_volume: number
}

export interface TimeSeriesPoint {
  timestamp: string
  kpi_value: number
  volume: number
  expected_value: number | null
  upper_band: number | null
  lower_band: number | null
  z_score: number | null
  is_anomaly: boolean
  severity: string
}

export interface AnomalyItem {
  timestamp: string
  metric_name: string
  actual_value: number
  expected_value: number
  residual: number
  z_score: number
  is_anomaly: boolean
  severity: 'CRITICAL' | 'MAJOR' | 'MINOR' | string
}

export interface DimensionSliceItem {
  dimension_name: string
  dimension_value: string
  expected_kpi: number
  actual_kpi: number
  delta: number
  volume: number
  variance_contribution_score: number
}

export interface InvestigationResponse {
  status: string
  metric_id: string
  metric_name: string
  domain: string
  slug: string | null
  observations: number
  anomaly_count: number
  z_threshold: number
  seasonal: 'add' | 'mul' | string
  dimensions: string[]
  peak_event: AnomalyItem | null
  anomalies: AnomalyItem[]
  slices: DimensionSliceItem[]
  time_series: TimeSeriesPoint[]
  artifacts: Record<string, string>
  duration_seconds: number
  cache_hit: boolean
  cache_backend: string
  cache_ttl_remaining: number | null
}
