import { AlertTriangle, BarChart3, Clock, Layers } from 'lucide-react'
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

export function KpiSummaryCards({ data }: KpiSummaryCardsProps) {
  const peak = data.peak_event
  const topSlice = data.slices[0]
  const severity = peak?.severity ?? 'NONE'

  return (
    <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
      <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5 shadow-lg">
        <div className="flex items-center justify-between text-xs font-medium uppercase tracking-wider text-slate-400">
          <span>Observations</span>
          <Clock className="h-4 w-4 text-cyan-400" />
        </div>
        <div className="mt-3 text-3xl font-bold text-white">{data.observations.toLocaleString()}</div>
        <p className="mt-1 text-xs text-slate-400">
          Domain: <span className="font-mono text-slate-200">{data.domain}</span>
        </p>
      </div>

      <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5 shadow-lg">
        <div className="flex items-center justify-between text-xs font-medium uppercase tracking-wider text-slate-400">
          <span>Flagged Anomalies</span>
          <AlertTriangle className="h-4 w-4 text-amber-400" />
        </div>
        <div className="mt-3 flex items-baseline gap-2.5">
          <span className="text-3xl font-bold text-white">{data.anomaly_count}</span>
          <span
            className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ring-1 ${
              SEVERITY_BADGE[severity] ?? SEVERITY_BADGE.NONE
            }`}
          >
            Peak: {severity}
          </span>
        </div>
        <p className="mt-1 text-xs text-slate-400">
          Threshold: <span className="font-mono text-slate-200">|Z| &gt; {data.z_threshold}</span>
        </p>
      </div>

      <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5 shadow-lg">
        <div className="flex items-center justify-between text-xs font-medium uppercase tracking-wider text-slate-400">
          <span>Peak Z-Score</span>
          <BarChart3 className="h-4 w-4 text-rose-400" />
        </div>
        <div className="mt-3 font-mono text-3xl font-bold text-white">
          {peak ? `${peak.z_score >= 0 ? '+' : ''}${peak.z_score.toFixed(2)}σ` : '—'}
        </div>
        <p className="mt-1 truncate text-xs text-slate-400">
          {peak ? peak.timestamp : 'No active incident'}
        </p>
      </div>

      <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5 shadow-lg">
        <div className="flex items-center justify-between text-xs font-medium uppercase tracking-wider text-slate-400">
          <span>Top Variance Driver</span>
          <Layers className="h-4 w-4 text-indigo-400" />
        </div>
        <div className="mt-3 truncate text-xl font-bold text-white">
          {topSlice ? `${topSlice.dimension_name}=${topSlice.dimension_value}` : '—'}
        </div>
        <p className="mt-1 text-xs text-slate-400">
          {topSlice
            ? `${(topSlice.variance_contribution_score * 100).toFixed(1)}% variance share`
            : 'No dimensional slices'}
        </p>
      </div>
    </section>
  )
}
