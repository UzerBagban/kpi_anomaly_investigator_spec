import { useMemo, useState } from 'react'
import { ArrowDownUp } from 'lucide-react'
import type { AnomalyItem } from '../types/kpi'

interface AnomalyTableProps {
  anomalies: AnomalyItem[]
  selectedTimestamp?: string | null
  onSelectTimestamp?: (timestamp: string | null) => void
}

const SEV_STYLES: Record<string, string> = {
  CRITICAL: 'bg-rose-500/15 text-rose-300 ring-rose-500/40',
  MAJOR: 'bg-amber-500/15 text-amber-300 ring-amber-500/40',
  MINOR: 'bg-cyan-500/15 text-cyan-300 ring-cyan-500/40',
}

type SortKey = 'timestamp' | 'z_score' | 'actual_value'

export function AnomalyTable({
  anomalies,
  selectedTimestamp = null,
  onSelectTimestamp,
}: AnomalyTableProps) {
  const [sevFilter, setSevFilter] = useState<string>('ALL')
  const [sortKey, setSortKey] = useState<SortKey>('timestamp')
  const [sortDesc, setSortDesc] = useState<boolean>(true)

  const handleSort = (key: SortKey) => {
    if (sortKey === key) {
      setSortDesc((prev) => !prev)
    } else {
      setSortKey(key)
      setSortDesc(true)
    }
  }

  const filtered = useMemo(() => {
    const base =
      sevFilter === 'ALL' ? anomalies : anomalies.filter((a) => a.severity === sevFilter)
    return [...base].sort((a, b) => {
      let cmp = 0
      if (sortKey === 'timestamp') {
        cmp = a.timestamp.localeCompare(b.timestamp)
      } else if (sortKey === 'z_score') {
        cmp = Math.abs(a.z_score) - Math.abs(b.z_score)
      } else {
        cmp = a.actual_value - b.actual_value
      }
      return sortDesc ? -cmp : cmp
    })
  }, [anomalies, sevFilter, sortKey, sortDesc])

  const selectedEvent = useMemo(
    () => anomalies.find((a) => a.timestamp === selectedTimestamp) ?? null,
    [anomalies, selectedTimestamp],
  )

  return (
    <div className="flex flex-col rounded-2xl border border-slate-800/90 bg-slate-900/60 p-5 shadow-lg backdrop-blur-sm">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-base font-semibold text-white">Detected Anomaly Events</h2>
          <p className="text-xs text-slate-400">Click a row to pin on the time-series chart</p>
        </div>
        <span className="rounded-full bg-slate-800/90 px-2.5 py-0.5 font-mono text-xs text-slate-300 tabular-nums">
          {filtered.length} / {anomalies.length} events
        </span>
      </div>

      {/* Severity Filter Pills */}
      <div className="mb-3 flex flex-wrap items-center gap-1.5">
        {(['ALL', 'CRITICAL', 'MAJOR', 'MINOR'] as const).map((sev) => (
          <button
            key={sev}
            type="button"
            onClick={() => setSevFilter(sev)}
            className={`rounded-md px-2 py-1 text-[11px] font-semibold transition ${
              sevFilter === sev
                ? 'bg-cyan-500/20 text-cyan-300 ring-1 ring-cyan-500/40'
                : 'bg-slate-800/70 text-slate-400 hover:text-slate-200'
            }`}
          >
            {sev}
          </button>
        ))}
      </div>

      {/* Selected Anomaly Inspector Strip */}
      {selectedEvent && (
        <div className="mb-3 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs">
          <div className="flex items-center gap-2">
            <span className="font-mono font-semibold text-rose-200">
              {selectedEvent.timestamp}
            </span>
            <span className="text-slate-300">
              Residual:{' '}
              <span className="font-mono font-semibold text-white">
                {selectedEvent.residual >= 0 ? '+' : ''}
                {selectedEvent.residual.toLocaleString(undefined, { maximumFractionDigits: 1 })}
              </span>
            </span>
          </div>
          <button
            type="button"
            onClick={() => onSelectTimestamp?.(null)}
            className="text-[11px] font-medium text-rose-300 hover:text-rose-200"
          >
            Unpin
          </button>
        </div>
      )}

      <div className="max-h-[340px] overflow-auto">
        <table className="w-full text-left text-xs">
          <thead className="sticky top-0 bg-slate-900/95 border-b border-slate-800 text-[11px] uppercase tracking-wider text-slate-400">
            <tr>
              <th className="py-2.5 pr-3">
                <button
                  type="button"
                  onClick={() => handleSort('timestamp')}
                  className="inline-flex items-center gap-1 hover:text-white"
                >
                  Timestamp
                  <ArrowDownUp className="h-3 w-3 opacity-60" />
                </button>
              </th>
              <th className="py-2.5 pr-3">Severity</th>
              <th className="py-2.5 pr-3 text-right">
                <button
                  type="button"
                  onClick={() => handleSort('z_score')}
                  className="inline-flex items-center gap-1 hover:text-white"
                >
                  Z-Score
                  <ArrowDownUp className="h-3 w-3 opacity-60" />
                </button>
              </th>
              <th className="py-2.5 pr-3 text-right">
                <button
                  type="button"
                  onClick={() => handleSort('actual_value')}
                  className="inline-flex items-center gap-1 hover:text-white"
                >
                  Actual
                  <ArrowDownUp className="h-3 w-3 opacity-60" />
                </button>
              </th>
              <th className="py-2.5 text-right">Expected</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800/70 tabular-nums">
            {filtered.length === 0 ? (
              <tr>
                <td colSpan={5} className="py-10 text-center text-slate-500">
                  No anomalies match the current filter.
                </td>
              </tr>
            ) : (
              filtered.map((ev) => {
                const isSelected = selectedTimestamp === ev.timestamp
                return (
                  <tr
                    key={ev.timestamp}
                    onClick={() =>
                      onSelectTimestamp?.(isSelected ? null : ev.timestamp)
                    }
                    className={`cursor-pointer transition ${
                      isSelected
                        ? 'bg-rose-500/15 ring-1 ring-inset ring-rose-500/30'
                        : 'hover:bg-slate-800/50'
                    }`}
                  >
                    <td className="py-2.5 pr-3 font-mono text-slate-200">{ev.timestamp}</td>
                    <td className="py-2.5 pr-3">
                      <span
                        className={`inline-block rounded-full px-2 py-0.5 text-[10px] font-semibold ring-1 ${
                          SEV_STYLES[ev.severity] ?? 'bg-slate-700 text-slate-200 ring-slate-600'
                        }`}
                      >
                        {ev.severity}
                      </span>
                    </td>
                    <td className="py-2.5 pr-3 text-right font-mono font-semibold text-cyan-300">
                      {ev.z_score >= 0 ? '+' : ''}
                      {ev.z_score.toFixed(2)}σ
                    </td>
                    <td className="py-2.5 pr-3 text-right font-mono text-slate-200">
                      {ev.actual_value.toLocaleString(undefined, { maximumFractionDigits: 1 })}
                    </td>
                    <td className="py-2.5 text-right font-mono text-slate-400">
                      {ev.expected_value.toLocaleString(undefined, { maximumFractionDigits: 1 })}
                    </td>
                  </tr>
                )
              })
            )}
          </tbody>
        </table>
      </div>
    </div>
  )
}
