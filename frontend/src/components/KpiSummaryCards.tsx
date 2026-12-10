import { AlertTriangle, ArrowDownRight, ArrowUpRight, Clock, Layers, TrendingUp } from 'lucide-react'
import type { InvestigationResponse } from '../types/kpi'

interface KpiSummaryCardsProps {
  data: InvestigationResponse
}

const SEVERITY_BADGE: Record<string, string> = {
  CRITICAL: 'bg-rose-500/15 text-rose-300 ring-rose-500/40',
  MAJOR: 'bg-amber-500/15 text-amber-300 ring-amber-500/40',
  MINOR: 'bg-cyan-500/15 text-cyan-300 ring-cyan-500/40',
  NONE: 'bg-emerald-500/15 text-emerald-300 ring-emerald-500/40',
}

function formatCompact(val: number): string {
  if (Math.abs(val) >= 1_000_000_000) return `${(val / 1_000_000_000).toFixed(2)}B`
  if (Math.abs(val) >= 1_000_000) return `${(val / 1_000_000).toFixed(2)}M`
  if (Math.abs(val) >= 1_000) return `${(val / 1_000).toFixed(1)}K`
  return val.toFixed(1)
}

export function KpiSummaryCards({ data }: KpiSummaryCardsProps) {
  const peak = data.peak_event
  const topSlice = data.slices[0]
  const severity = peak?.severity ?? 'NONE'
  const latestPoint = data.time_series[data.time_series.length - 1]
  const anomalyRate = data.observations > 0 ? (data.anomaly_count / data.observations) * 100 : 0

  const severityCounts = data.anomalies.reduce<Record<string, number>>((acc, a) => {
    acc[a.severity] = (acc[a.severity] ?? 0) + 1
    return acc
  }, {})

  const peakPctDiff =
    peak && peak.expected_value !== 0
      ? ((peak.actual_value - peak.expected_value) / Math.abs(peak.expected_value)) * 100
      : null

  const topSharePct = topSlice ? topSlice.variance_contribution_score * 100 : 0

  return (
    <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
      {/* Card 1: Observations & Latest Value */}
      <div className="group relative overflow-hidden rounded-2xl border border-slate-800/90 bg-slate-900/60 p-5 shadow-lg backdrop-blur-sm transition hover:border-cyan-500/30">
        <div className="flex items-center justify-between">
          <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            Observations
          </span>
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-cyan-500/10 text-cyan-400 ring-1 ring-cyan-500/20">
            <Clock className="h-4 w-4" />
          </div>
        </div>
        <div className="mt-3 flex items-baseline justify-between gap-2">
          <span className="text-3xl font-bold tracking-tight text-white tabular-nums">
            {data.observations.toLocaleString()}
          </span>
          {latestPoint && (
            <span className="rounded-md bg-slate-800/90 px-2 py-0.5 font-mono text-xs text-cyan-300 tabular-nums">
              Latest: {formatCompact(latestPoint.kpi_value)}
            </span>
          )}
        </div>
        <div className="mt-2.5 flex items-center justify-between text-xs text-slate-400">
          <span>
            Domain: <span className="font-mono text-slate-200">{data.domain}</span>
          </span>
          <span className="font-mono text-[11px] text-slate-500 uppercase">{data.seasonal}</span>
        </div>
      </div>

      {/* Card 2: Flagged Anomalies */}
      <div className="group relative overflow-hidden rounded-2xl border border-slate-800/90 bg-slate-900/60 p-5 shadow-lg backdrop-blur-sm transition hover:border-amber-500/30">
        <div className="flex items-center justify-between">
          <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            Flagged Anomalies
          </span>
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-amber-500/10 text-amber-400 ring-1 ring-amber-500/20">
            <AlertTriangle className="h-4 w-4" />
          </div>
        </div>
        <div className="mt-3 flex items-baseline gap-2.5">
          <span className="text-3xl font-bold tracking-tight text-white tabular-nums">
            {data.anomaly_count}
          </span>
          <span
            className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ring-1 ${
              SEVERITY_BADGE[severity] ?? SEVERITY_BADGE.NONE
            }`}
          >
            {severity === 'NONE' ? 'Healthy' : `Peak: ${severity}`}
          </span>
          <span className="ml-auto font-mono text-xs text-slate-400 tabular-nums">
            {anomalyRate.toFixed(1)}%
          </span>
        </div>
        <div className="mt-2.5 flex flex-wrap items-center gap-1.5 text-[11px] text-slate-400">
          <span className="font-mono text-slate-300">|Z| &gt; {data.z_threshold}</span>
          {(['CRITICAL', 'MAJOR', 'MINOR'] as const).map((sev) =>
            severityCounts[sev] ? (
              <span
                key={sev}
                className={`rounded px-1.5 py-0.5 font-mono text-[10px] ring-1 ${SEVERITY_BADGE[sev]}`}
              >
                {severityCounts[sev]} {sev[0]}
              </span>
            ) : null,
          )}
        </div>
      </div>

      {/* Card 3: Peak Z-Score */}
      <div className="group relative overflow-hidden rounded-2xl border border-slate-800/90 bg-slate-900/60 p-5 shadow-lg backdrop-blur-sm transition hover:border-rose-500/30">
        <div className="flex items-center justify-between">
          <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            Peak Z-Score
          </span>
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-rose-500/10 text-rose-400 ring-1 ring-rose-500/20">
            <TrendingUp className="h-4 w-4" />
          </div>
        </div>
        <div className="mt-3 flex items-baseline gap-2.5">
          <span className="font-mono text-3xl font-bold tracking-tight text-white tabular-nums">
            {peak ? `${peak.z_score >= 0 ? '+' : ''}${peak.z_score.toFixed(2)}σ` : '—'}
          </span>
          {peakPctDiff !== null && (
            <span
              className={`inline-flex items-center gap-0.5 rounded-md px-1.5 py-0.5 font-mono text-xs font-semibold tabular-nums ${
                peakPctDiff >= 0
                  ? 'bg-emerald-500/10 text-emerald-300'
                  : 'bg-rose-500/10 text-rose-300'
              }`}
            >
              {peakPctDiff >= 0 ? (
                <ArrowUpRight className="h-3.5 w-3.5" />
              ) : (
                <ArrowDownRight className="h-3.5 w-3.5" />
              )}
              {Math.abs(peakPctDiff).toFixed(1)}%
            </span>
          )}
        </div>
        <p className="mt-2.5 truncate font-mono text-xs text-slate-400">
          {peak ? peak.timestamp : 'No active incident'}
        </p>
      </div>

      {/* Card 4: Top Variance Driver */}
      <div className="group relative overflow-hidden rounded-2xl border border-slate-800/90 bg-slate-900/60 p-5 shadow-lg backdrop-blur-sm transition hover:border-indigo-500/30">
        <div className="flex items-center justify-between">
          <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            Top Variance Driver
          </span>
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-500/10 text-indigo-400 ring-1 ring-indigo-500/20">
            <Layers className="h-4 w-4" />
          </div>
        </div>
        <div className="mt-3 truncate text-lg font-bold tracking-tight text-white" title={topSlice ? `${topSlice.dimension_name}=${topSlice.dimension_value}` : ''}>
          {topSlice ? (
            <>
              <span className="font-mono text-xs font-medium text-indigo-300">
                {topSlice.dimension_name}=
              </span>
              <span>{topSlice.dimension_value}</span>
            </>
          ) : (
            '—'
          )}
        </div>
        <div className="mt-2.5">
          {topSlice ? (
            <div className="flex items-center gap-2.5">
              <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-slate-800">
                <div
                  className="h-full rounded-full bg-gradient-to-r from-cyan-400 to-indigo-400"
                  style={{ width: `${Math.min(100, topSharePct)}%` }}
                />
              </div>
              <span className="font-mono text-xs font-semibold text-slate-200 tabular-nums">
                {topSharePct.toFixed(1)}% share
              </span>
            </div>
          ) : (
            <p className="text-xs text-slate-500">No dimensional slices</p>
          )}
        </div>
      </div>
    </section>
  )
}
