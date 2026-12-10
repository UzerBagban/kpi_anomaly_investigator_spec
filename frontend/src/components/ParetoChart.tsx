import { useEffect, useMemo, useState } from 'react'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import type { DimensionSliceItem } from '../types/kpi'

interface ParetoChartProps {
  slices: DimensionSliceItem[]
  selectedSliceKey?: string | null
  onSelectSlice?: (key: string | null) => void
}

const BAR_COLORS = ['#22d3ee', '#38bdf8', '#60a5fa', '#818cf8', '#a78bfa', '#c084fc']

export function ParetoChart({
  slices,
  selectedSliceKey = null,
  onSelectSlice,
}: ParetoChartProps) {
  const [dimFilter, setDimFilter] = useState<string>('ALL')

  const dimensionNames = useMemo(() => {
    const names = Array.from(new Set(slices.map((s) => s.dimension_name)))
    return names
  }, [slices])

  useEffect(() => {
    if (dimFilter !== 'ALL' && !dimensionNames.includes(dimFilter)) {
      setDimFilter('ALL')
    }
  }, [dimFilter, dimensionNames])

  const data = useMemo(() => {
    const filtered =
      dimFilter === 'ALL' ? slices : slices.filter((s) => s.dimension_name === dimFilter)
    let cumulative = 0
    return filtered.slice(0, 8).map((s) => {
      const sharePct = Number((s.variance_contribution_score * 100).toFixed(2))
      cumulative = Number(Math.min(100, cumulative + sharePct).toFixed(1))
      return {
        key: `${s.dimension_name}:${s.dimension_value}`,
        label:
          dimFilter === 'ALL' ? `${s.dimension_name}=${s.dimension_value}` : s.dimension_value,
        fullLabel: `${s.dimension_name}=${s.dimension_value}`,
        sharePct,
        cumulativePct: cumulative,
        delta: s.delta,
        volume: s.volume,
      }
    })
  }, [slices, dimFilter])

  return (
    <div className="flex h-full flex-col rounded-2xl border border-slate-800/90 bg-slate-900/60 p-5 shadow-lg backdrop-blur-sm">
      <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 className="text-base font-semibold text-white">Dimensional Variance Pareto</h2>
          <p className="mt-0.5 text-xs text-slate-400">
            Click a bar to highlight · Ranked by weighted variance share
          </p>
        </div>
        {selectedSliceKey && (
          <button
            type="button"
            onClick={() => onSelectSlice?.(null)}
            className="rounded-full bg-cyan-500/15 px-2 py-0.5 font-mono text-[10px] text-cyan-300 ring-1 ring-cyan-500/30 hover:bg-cyan-500/25"
          >
            Clear filter ×
          </button>
        )}
      </div>

      {dimensionNames.length > 1 && (
        <div className="mb-3 flex flex-wrap gap-1.5">
          <button
            type="button"
            onClick={() => setDimFilter('ALL')}
            className={`rounded-md px-2 py-1 text-[11px] font-medium transition ${
              dimFilter === 'ALL'
                ? 'bg-cyan-500/20 text-cyan-300 ring-1 ring-cyan-500/40'
                : 'bg-slate-800/70 text-slate-400 hover:text-slate-200'
            }`}
          >
            All
          </button>
          {dimensionNames.map((name) => (
            <button
              key={name}
              type="button"
              onClick={() => setDimFilter(name)}
              className={`rounded-md px-2 py-1 font-mono text-[11px] transition ${
                dimFilter === name
                  ? 'bg-cyan-500/20 text-cyan-300 ring-1 ring-cyan-500/40'
                  : 'bg-slate-800/70 text-slate-400 hover:text-slate-200'
              }`}
            >
              {name}
            </button>
          ))}
        </div>
      )}

      {data.length === 0 ? (
        <div className="flex flex-1 items-center justify-center py-16 text-sm text-slate-500">
          No dimensional slices available for this metric.
        </div>
      ) : (
        <div className="h-[320px] w-full flex-1">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart
              data={data}
              layout="vertical"
              margin={{ top: 4, right: 20, left: 8, bottom: 4 }}
            >
              <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" horizontal={false} />
              <XAxis
                type="number"
                unit="%"
                tick={{ fill: '#94a3b8', fontSize: 11 }}
                stroke="#334155"
              />
              <YAxis
                type="category"
                dataKey="label"
                width={150}
                tick={{ fill: '#cbd5e1', fontSize: 11 }}
                stroke="#334155"
              />
              <Tooltip
                cursor={{ fill: 'rgba(148, 163, 184, 0.08)' }}
                content={({ active, payload }) => {
                  if (!active || !payload || payload.length === 0) return null
                  const row = payload[0].payload as (typeof data)[number]
                  return (
                    <div className="rounded-xl border border-slate-700/90 bg-slate-950/95 p-3 text-xs shadow-2xl">
                      <div className="mb-1.5 font-mono font-semibold text-white">
                        {row.fullLabel}
                      </div>
                      <div className="space-y-1 tabular-nums">
                        <div className="flex justify-between gap-4">
                          <span className="text-slate-400">Variance Share</span>
                          <span className="font-mono font-semibold text-cyan-300">
                            {row.sharePct}%
                          </span>
                        </div>
                        <div className="flex justify-between gap-4">
                          <span className="text-slate-400">Cumulative</span>
                          <span className="font-mono text-indigo-300">{row.cumulativePct}%</span>
                        </div>
                        <div className="flex justify-between gap-4">
                          <span className="text-slate-400">Volume</span>
                          <span className="font-mono text-slate-200">
                            {row.volume.toLocaleString()}
                          </span>
                        </div>
                      </div>
                    </div>
                  )
                }}
              />
              <Bar
                dataKey="sharePct"
                radius={[0, 6, 6, 0]}
                isAnimationActive={false}
                className="cursor-pointer"
                onClick={(entry) => {
                  if (!entry || !onSelectSlice) return
                  const key = (entry as { key?: string }).key
                  if (key) {
                    onSelectSlice(selectedSliceKey === key ? null : key)
                  }
                }}
              >
                {data.map((entry, idx) => {
                  const isDimmed = selectedSliceKey !== null && selectedSliceKey !== entry.key
                  return (
                    <Cell
                      key={entry.key}
                      fill={BAR_COLORS[idx % BAR_COLORS.length]}
                      fillOpacity={isDimmed ? 0.28 : 1}
                    />
                  )
                })}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
    </div>
  )
}
