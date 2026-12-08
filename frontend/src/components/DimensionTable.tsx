import type { DimensionSliceItem } from '../types/kpi'

interface DimensionTableProps {
  slices: DimensionSliceItem[]
}

export function DimensionTable({ slices }: DimensionTableProps) {
  return (
    <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5 shadow-lg">
      <div className="mb-3 flex items-center justify-between">
        <h2 className="text-base font-semibold text-white">Root-Cause Dimensional Slices</h2>
        <span className="rounded-full bg-slate-800 px-2.5 py-0.5 font-mono text-xs text-slate-300">
          Top {slices.length}
        </span>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-slate-800 text-[11px] uppercase tracking-wider text-slate-400">
            <tr>
              <th className="py-2.5 pr-3">Dimension</th>
              <th className="py-2.5 pr-3">Value</th>
              <th className="py-2.5 pr-3 text-right">Delta</th>
              <th className="py-2.5 pr-3 text-right">Volume</th>
              <th className="py-2.5 text-right">Share</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800/70">
            {slices.length === 0 ? (
              <tr>
                <td colSpan={5} className="py-8 text-center text-slate-500">
                  No dimensional slices met the minimum sample size.
                </td>
              </tr>
            ) : (
              slices.map((s) => {
                const share = s.variance_contribution_score * 100
                return (
                  <tr
                    key={`${s.dimension_name}:${s.dimension_value}`}
                    className="hover:bg-slate-800/40"
                  >
                    <td className="py-2.5 pr-3 font-mono text-slate-400">{s.dimension_name}</td>
                    <td className="py-2.5 pr-3 font-medium text-white">{s.dimension_value}</td>
                    <td
                      className={`py-2.5 pr-3 text-right font-mono ${
                        s.delta >= 0 ? 'text-emerald-300' : 'text-rose-300'
                      }`}
                    >
                      {s.delta >= 0 ? '+' : ''}
                      {s.delta.toLocaleString(undefined, { maximumFractionDigits: 1 })}
                    </td>
                    <td className="py-2.5 pr-3 text-right font-mono text-slate-300">
                      {s.volume.toLocaleString()}
                    </td>
                    <td className="py-2.5 text-right">
                      <div className="flex items-center justify-end gap-2">
                        <div className="h-1.5 w-16 overflow-hidden rounded-full bg-slate-800">
                          <div
                            className="h-full rounded-full bg-cyan-400"
                            style={{ width: `${Math.min(100, share)}%` }}
                          />
                        </div>
                        <span className="w-11 font-mono text-slate-200">{share.toFixed(1)}%</span>
                      </div>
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
