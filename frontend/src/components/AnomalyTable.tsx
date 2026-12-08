import type { AnomalyItem } from '../types/kpi'

interface AnomalyTableProps {
  anomalies: AnomalyItem[]
}

const SEV_STYLES: Record<string, string> = {
  CRITICAL: 'bg-rose-500/15 text-rose-300 ring-rose-500/40',
  MAJOR: 'bg-amber-500/15 text-amber-300 ring-amber-500/40',
  MINOR: 'bg-cyan-500/15 text-cyan-300 ring-cyan-500/40',
}

export function AnomalyTable({ anomalies }: AnomalyTableProps) {
  return (
    <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5 shadow-lg">
      <div className="mb-3 flex items-center justify-between">
        <h2 className="text-base font-semibold text-white">Detected Anomaly Events</h2>
        <span className="rounded-full bg-slate-800 px-2.5 py-0.5 font-mono text-xs text-slate-300">
          {anomalies.length} events
        </span>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-slate-800 text-[11px] uppercase tracking-wider text-slate-400">
            <tr>
              <th className="py-2.5 pr-3">Timestamp</th>
              <th className="py-2.5 pr-3">Severity</th>
              <th className="py-2.5 pr-3 text-right">Z-Score</th>
              <th className="py-2.5 pr-3 text-right">Actual</th>
              <th className="py-2.5 text-right">Expected</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800/70">
            {anomalies.length === 0 ? (
              <tr>
                <td colSpan={5} className="py-8 text-center text-slate-500">
                  No anomalies exceeded the Z-score threshold.
                </td>
              </tr>
            ) : (
              anomalies.map((ev) => (
                <tr key={ev.timestamp} className="hover:bg-slate-800/40">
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
                    {ev.z_score.toFixed(2)}
                  </td>
                  <td className="py-2.5 pr-3 text-right font-mono text-slate-200">
                    {ev.actual_value.toLocaleString(undefined, { maximumFractionDigits: 1 })}
                  </td>
                  <td className="py-2.5 text-right font-mono text-slate-400">
                    {ev.expected_value.toLocaleString(undefined, { maximumFractionDigits: 1 })}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  )
}
