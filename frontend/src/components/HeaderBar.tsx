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

const Z_PRESETS = [2.0, 2.5, 3.0]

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
    <header className="sticky top-0 z-30 border-b border-slate-800/80 bg-[#070b16]/90 backdrop-blur-xl">
      {loading && (
        <div className="h-0.5 w-full overflow-hidden bg-slate-900">
          <div className="h-full w-1/3 animate-pulse bg-gradient-to-r from-cyan-400 via-indigo-400 to-cyan-400" />
        </div>
      )}

      <div className="mx-auto flex max-w-[1440px] flex-col gap-3 px-4 py-3 sm:px-6 xl:flex-row xl:items-center xl:justify-between">
        {/* Brand & Telemetry Status */}
        <div className="flex min-w-0 items-center gap-3">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-cyan-400 to-indigo-600 shadow-lg shadow-cyan-500/20 ring-1 ring-white/15">
            <Activity className="h-5 w-5 text-white" />
          </div>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="truncate text-base font-bold tracking-tight text-white sm:text-lg">
                KPI Anomaly Investigator
              </h1>
              <span
                className={`inline-flex shrink-0 items-center gap-1.5 rounded-full px-2.5 py-0.5 text-[11px] font-medium ring-1 ${
                  isRedis
                    ? 'bg-emerald-500/10 text-emerald-300 ring-emerald-500/30'
                    : 'bg-amber-500/10 text-amber-300 ring-amber-500/30'
                }`}
              >
                <span
                  className={`h-1.5 w-1.5 rounded-full ${
                    isRedis ? 'bg-emerald-400' : 'bg-amber-400'
                  }`}
                />
                <Database className="h-3 w-3" />
                <span>{isRedis ? 'Redis' : 'Memory'}</span>
                {cacheHit !== null && (
                  <span className="font-mono text-[10px] opacity-85">
                    {cacheHit ? 'HIT' : 'LIVE'}
                  </span>
                )}
              </span>
              {durationSeconds !== null && (
                <span className="hidden shrink-0 rounded-full border border-slate-700/80 bg-slate-900/90 px-2 py-0.5 font-mono text-[11px] text-slate-300 sm:inline-block tabular-nums">
                  {durationSeconds.toFixed(2)}s
                </span>
              )}
            </div>
            <p className="hidden truncate text-xs text-slate-400 sm:block">
              Holt-Winters seasonal baselines · Parallel dimensional attribution · Executive post-mortems
            </p>
          </div>
        </div>

        {/* Control Cluster */}
        <div className="flex flex-wrap items-center gap-2 xl:flex-nowrap">
          <select
            aria-label="Select KPI Metric"
            value={selectedMetric}
            onChange={(e) => onSelectMetric(e.target.value)}
            className="h-9 min-w-[220px] max-w-xs rounded-lg border border-slate-700/80 bg-slate-900/90 px-3 text-xs font-medium text-slate-100 transition hover:border-slate-600 focus:border-cyan-500 focus:outline-none"
          >
            {metrics.map((m) => (
              <option key={m.metric_id} value={m.metric_id}>
                {m.metric_name} ({m.metric_id})
              </option>
            ))}
          </select>

          {/* Z-Threshold Presets + Input */}
          <div className="flex h-9 items-center rounded-lg border border-slate-700/80 bg-slate-900/90 p-0.5">
            <span className="px-2 text-[11px] font-medium text-slate-400">Z≥</span>
            {Z_PRESETS.map((preset) => (
              <button
                key={preset}
                type="button"
                onClick={() => onChangeZThreshold(preset)}
                className={`rounded-md px-2 py-1 font-mono text-[11px] font-semibold transition ${
                  Math.abs(zThreshold - preset) < 0.01
                    ? 'bg-cyan-500/20 text-cyan-300 ring-1 ring-cyan-500/40'
                    : 'text-slate-400 hover:text-slate-200'
                }`}
              >
                {preset.toFixed(1)}
              </button>
            ))}
            <input
              aria-label="Custom Z-Score Threshold"
              type="number"
              min={1}
              max={6}
              step={0.1}
              value={zDraft}
              onChange={(e) => setZDraft(e.target.value)}
              onBlur={commitZThreshold}
              onKeyDown={(e) => {
                if (e.key === 'Enter') commitZThreshold()
              }}
              className="ml-1 w-12 border-l border-slate-700/80 bg-transparent pl-2 font-mono text-xs font-semibold text-cyan-300 focus:outline-none tabular-nums"
            />
          </div>

          {/* Seasonality Segmented Control */}
          <div
            role="group"
            aria-label="Seasonality Mode"
            className="flex h-9 items-center rounded-lg border border-slate-700/80 bg-slate-900/90 p-0.5"
          >
            {(['add', 'mul'] as const).map((mode) => (
              <button
                key={mode}
                type="button"
                onClick={() => onChangeSeasonal(mode)}
                className={`rounded-md px-2.5 py-1 text-[11px] font-semibold uppercase tracking-wide transition ${
                  seasonal === mode
                    ? 'bg-indigo-500/25 text-indigo-200 ring-1 ring-indigo-500/40'
                    : 'text-slate-400 hover:text-slate-200'
                }`}
              >
                {mode === 'add' ? 'Additive' : 'Mult'}
              </button>
            ))}
          </div>

          <button
            type="button"
            onClick={onRefresh}
            disabled={loading}
            className="inline-flex h-9 shrink-0 items-center gap-1.5 rounded-lg bg-gradient-to-r from-cyan-500 to-sky-400 px-3.5 text-xs font-semibold text-slate-950 shadow-sm shadow-cyan-500/25 transition hover:brightness-110 disabled:opacity-50"
          >
            {loading ? (
              <RefreshCw className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Sparkles className="h-3.5 w-3.5" />
            )}
            <span>{loading ? 'Analyzing…' : 'Re-Run'}</span>
          </button>

          <button
            type="button"
            onClick={onInvalidateCache}
            title="Clear Redis / Memory Cache"
            className="inline-flex h-9 shrink-0 items-center gap-1.5 rounded-lg border border-slate-700/80 bg-slate-900/90 px-3 text-xs font-medium text-slate-300 transition hover:border-rose-500/40 hover:bg-rose-500/10 hover:text-rose-300"
          >
            <Trash2 className="h-3.5 w-3.5" />
            <span className="hidden sm:inline">Flush</span>
          </button>
        </div>
      </div>
    </header>
  )
}
