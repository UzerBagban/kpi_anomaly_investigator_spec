import { useEffect, useState } from 'react'
import { Activity, Database, RefreshCw, Sparkles, Trash2 } from 'lucide-react'
import type { HealthStatus, MetricSummary } from '../types/kpi'

interface HeaderBarProps {
  metrics: MetricSummary[]
  selectedMetric: string
  onSelectMetric: (metricId: string) => void
  zThreshold: number
  onChangeZThreshold: (z: number) => void
  seasonal: 'add' | 'mul'
  onChangeSeasonal: (s: 'add' | 'mul') => void
  loading: boolean
  onRefresh: () => void
  onInvalidateCache: () => void
  health: HealthStatus | null
  cacheHit: boolean | null
  cacheBackend: string | null
  durationSeconds: number | null
}

export function HeaderBar({
  metrics,
  selectedMetric,
  onSelectMetric,
  zThreshold,
  onChangeZThreshold,
  seasonal,
  onChangeSeasonal,
  loading,
  onRefresh,
  onInvalidateCache,
  health,
  cacheHit,
  cacheBackend,
  durationSeconds,
}: HeaderBarProps) {
  const isRedis = (cacheBackend ?? health?.cache_backend) === 'redis'
  const [zDraft, setZDraft] = useState<string>(String(zThreshold))

  useEffect(() => {
    setZDraft(String(zThreshold))
  }, [zThreshold])

  const commitZThreshold = () => {
    const parsed = Number(zDraft)
    if (!Number.isFinite(parsed)) {
      setZDraft(String(zThreshold))
      return
    }
    const clamped = Math.min(6, Math.max(1, Number(parsed.toFixed(2))))
    setZDraft(String(clamped))
    if (clamped !== zThreshold) {
      onChangeZThreshold(clamped)
    }
  }

  return (
    <header className="sticky top-0 z-20 border-b border-slate-800/80 bg-slate-950/85 backdrop-blur-md">
      <div className="mx-auto flex max-w-7xl flex-col gap-4 px-4 py-4 sm:px-6 lg:flex-row lg:items-center lg:justify-between">
        <div className="flex items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-gradient-to-br from-cyan-500 to-indigo-600 shadow-lg shadow-cyan-500/20">
            <Activity className="h-6 w-6 text-white" />
          </div>
          <div>
            <div className="flex items-center gap-2.5">
              <h1 className="text-lg font-bold tracking-tight text-white sm:text-xl">
                KPI Anomaly &amp; Variance Investigator
              </h1>
              <span
                className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ${
                  isRedis
                    ? 'bg-emerald-500/10 text-emerald-300 ring-emerald-500/30'
                    : 'bg-amber-500/10 text-amber-300 ring-amber-500/30'
                }`}
              >
                <Database className="h-3 w-3" />
                {isRedis ? 'Redis Cache' : 'Memory Cache'}
                {cacheHit !== null && (
                  <span className="ml-1 text-[11px] opacity-80">
                    • {cacheHit ? 'HIT' : 'LIVE'}
                  </span>
                )}
              </span>
              {durationSeconds !== null && (
                <span className="hidden rounded-full bg-slate-800 px-2 py-0.5 font-mono text-[11px] text-slate-300 sm:inline-block">
                  {durationSeconds.toFixed(2)}s
                </span>
              )}
            </div>
            <p className="text-xs text-slate-400">
              Holt-Winters seasonal detection, parallel dimensional attribution &amp; executive post-mortems
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <select
            aria-label="Select KPI Metric"
            value={selectedMetric}
            onChange={(e) => onSelectMetric(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm font-medium text-slate-100 focus:border-cyan-500 focus:outline-none"
          >
            {metrics.map((m) => (
              <option key={m.metric_id} value={m.metric_id}>
                {m.metric_name} ({m.metric_id})
              </option>
            ))}
          </select>

          <label className="flex items-center gap-2 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-slate-300">
            <span>Z ≥</span>
            <input
              type="number"
              min={1}
              max={6}
              step={0.1}
              value={zDraft}
              onChange={(e) => setZDraft(e.target.value)}
              onBlur={commitZThreshold}
              onKeyDown={(e) => {
                if (e.key === 'Enter') {
                  commitZThreshold()
                }
              }}
              className="w-14 bg-transparent font-mono text-sm font-semibold text-cyan-300 focus:outline-none"
            />
          </label>

          <select
            aria-label="Seasonality Mode"
            value={seasonal}
            onChange={(e) => onChangeSeasonal(e.target.value as 'add' | 'mul')}
            className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-xs font-medium text-slate-200 focus:border-cyan-500 focus:outline-none"
          >
            <option value="add">Additive (add)</option>
            <option value="mul">Multiplicative (mul)</option>
          </select>

          <button
            type="button"
            onClick={onRefresh}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-500 px-3.5 py-2 text-xs font-semibold text-slate-950 shadow-sm shadow-cyan-500/30 transition hover:bg-cyan-400 disabled:opacity-50"
          >
            {loading ? (
              <RefreshCw className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Sparkles className="h-3.5 w-3.5" />
            )}
            {loading ? 'Analyzing...' : 'Re-Run Live'}
          </button>

          <button
            type="button"
            onClick={onInvalidateCache}
            title="Clear Redis / Memory Cache"
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-xs font-medium text-slate-300 transition hover:border-rose-500/40 hover:text-rose-300"
          >
            <Trash2 className="h-3.5 w-3.5" />
            Flush Cache
          </button>
        </div>
      </div>
    </header>
  )
}
