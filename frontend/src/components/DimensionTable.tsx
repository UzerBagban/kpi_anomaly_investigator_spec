import { useMemo, useState } from 'react'
import { ArrowDownUp, Search } from 'lucide-react'
import type { DimensionSliceItem } from '../types/kpi'

interface DimensionTableProps {
  slices: DimensionSliceItem[]
  selectedSliceKey?: string | null
  onSelectSlice?: (key: string | null) => void
}

type SortKey = 'share' | 'volume' | 'delta'

export function DimensionTable({
  slices,
  selectedSliceKey = null,
  onSelectSlice,
}: DimensionTableProps) {
  const [query, setQuery] = useState('')
  const [sortKey, setSortKey] = useState<SortKey>('share')
  const [sortDesc, setSortDesc] = useState(true)

  const handleSort = (key: SortKey) => {
    if (sortKey === key) {
      setSortDesc((prev) => !prev)
    } else {
      setSortKey(key)
      setSortDesc(true)
    }
  }

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    const base = q
      ? slices.filter(
          (s) =>
            s.dimension_name.toLowerCase().includes(q) ||
            s.dimension_value.toLowerCase().includes(q),
        )
      : slices

    return [...base].sort((a, b) => {
      let cmp = 0
      if (sortKey === 'share') {
        cmp = a.variance_contribution_score - b.variance_contribution_score
      } else if (sortKey === 'volume') {
        cmp = a.volume - b.volume
      } else {
        cmp = Math.abs(a.delta) - Math.abs(b.delta)
      }
      return sortDesc ? -cmp : cmp
    })
  }, [slices, query, sortKey, sortDesc])

  return (
    <div className="flex flex-col rounded-2xl border border-slate-800/90 bg-slate-900/60 p-5 shadow-lg backdrop-blur-sm">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-base font-semibold text-white">Root-Cause Dimensional Slices</h2>
          <p className="text-xs text-slate-400">Click a slice to highlight in Pareto chart</p>
        </div>
        <span className="rounded-full bg-slate-800/90 px-2.5 py-0.5 font-mono text-xs text-slate-300 tabular-nums">
          {filtered.length} / {slices.length} slices
        </span>
      </div>

      {/* Search Bar */}
      <div className="relative mb-3">
        <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-500" />
        <input
          type="text"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Filter by dimension or value (e.g. mobile-web, region)…"
          className="h-8 w-full rounded-lg border border-slate-700/80 bg-slate-950/70 pl-8 pr-3 text-xs text-slate-200 placeholder:text-slate-500 focus:border-cyan-500 focus:outline-none"
        />
      </div>

      <div className="max-h-[340px] overflow-auto">
        <table className="w-full text-left text-xs">
          <thead className="sticky top-0 border-b border-slate-800 bg-slate-900/95 text-[11px] uppercase tracking-wider text-slate-400">
            <tr>
              <th className="py-2.5 pr-3">Dimension</th>
              <th className="py-2.5 pr-3">Value</th>
              <th className="py-2.5 pr-3 text-right">
                <button
                  type="button"
                  onClick={() => handleSort('delta')}
                  className="inline-flex items-center gap-1 hover:text-white"
                >
                  Delta
                  <ArrowDownUp className="h-3 w-3 opacity-60" />
                </button>
              </th>
              <th className="py-2.5 pr-3 text-right">
                <button
                  type="button"
                  onClick={() => handleSort('volume')}
                  className="inline-flex items-center gap-1 hover:text-white"
                >
                  Volume
                  <ArrowDownUp className="h-3 w-3 opacity-60" />
                </button>
              </th>
              <th className="py-2.5 text-right">
                <button
                  type="button"
                  onClick={() => handleSort('share')}
                  className="inline-flex items-center gap-1 hover:text-white"
                >
                  Share
                  <ArrowDownUp className="h-3 w-3 opacity-60" />
                </button>
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800/70 tabular-nums">
            {filtered.length === 0 ? (
              <tr>
                <td colSpan={5} className="py-10 text-center text-slate-500">
                  No dimensional slices match your search.
                </td>
              </tr>
            ) : (
              filtered.map((s) => {
                const key = `${s.dimension_name}:${s.dimension_value}`
                const share = s.variance_contribution_score * 100
                const isSelected = selectedSliceKey === key
                return (
                  <tr
                    key={key}
                    onClick={() => onSelectSlice?.(isSelected ? null : key)}
                    className={`cursor-pointer transition ${
                      isSelected
                        ? 'bg-cyan-500/15 ring-1 ring-inset ring-cyan-500/30'
                        : 'hover:bg-slate-800/50'
                    }`}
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
                            className="h-full rounded-full bg-gradient-to-r from-cyan-400 to-indigo-400"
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
