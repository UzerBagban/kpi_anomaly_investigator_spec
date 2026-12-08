import type {
  HealthStatus,
  InvestigationResponse,
  MetricSummary,
} from '../types/kpi'

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { 'Content-Type': 'application/json' },
    ...init,
  })
  if (!res.ok) {
    const text = await res.text()
    throw new Error(text || `Request failed with status ${res.status}`)
  }
  return res.json() as Promise<T>
}

export function fetchHealth(): Promise<HealthStatus> {
  return requestJson<HealthStatus>('/api/health')
}

export function fetchMetrics(refresh = false): Promise<MetricSummary[]> {
  return requestJson<MetricSummary[]>(`/api/metrics?refresh=${refresh}`)
}

export function runInvestigation(params: {
  metricId: string
  zThreshold: number
  seasonal: 'add' | 'mul'
  refresh?: boolean
  signal?: AbortSignal
}): Promise<InvestigationResponse> {
  return requestJson<InvestigationResponse>(
    `/api/metrics/${encodeURIComponent(params.metricId)}/investigate`,
    {
      method: 'POST',
      signal: params.signal,
      body: JSON.stringify({
        z_threshold: params.zThreshold,
        seasonal: params.seasonal,
        min_sample_size: 100,
        top_k: 10,
        refresh: Boolean(params.refresh),
      }),
    },
  )
}

export function invalidateCache(): Promise<{ status: string; backend: string; deleted: number }> {
  return requestJson('/api/cache/invalidate', { method: 'POST' })
}
