import { useMemo, useState } from 'react'
import {
  Area,
  Brush,
  CartesianGrid,
  ComposedChart,
  Line,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import type { TimeSeriesPoint } from '../types/kpi'

interface TimeSeriesChartProps {
  points: TimeSeriesPoint[]
  zThreshold: number
  selectedTimestamp?: string | null
  onSelectTimestamp?: (timestamp: string | null) => void
}

type ChartViewMode = 'corridor' | 'zscore'
type WindowRange = 'all' | '72' | '24'

function formatCompact(val: number): string {
  if (Math.abs(val) >= 1_000_000_000) return `${(val / 1_000_000_000).toFixed(2)}B`
  if (Math.abs(val) >= 1_000_000) return `${(val / 1_000_000).toFixed(2)}M`
  if (Math.abs(val) >= 1_000) return `${(val / 1_000).toFixed(1)}K`
  return val.toFixed(0)
}

interface CustomTooltipProps {
  active?: boolean
  payload?: Array<{ payload: TimeSeriesPoint & { shortTs: string } }>
}

function CustomChartTooltip({ active, payload }: CustomTooltipProps) {
  if (!active || !payload || payload.length === 0) return null
  const pt = payload[0].payload
  return (
    <div className="min-w-[210px] rounded-xl border border-slate-700/90 bg-slate-950/95 p-3 text-xs shadow-2xl backdrop-blur-md">
      <div className="mb-2 flex items-center justify-between gap-3 border-b border-slate-800 pb-1.5">
        <span className="font-mono font-semibold text-slate-200">{pt.timestamp}</span>
        {pt.is_anomaly && (
          <span className="rounded-full bg-rose-500/20 px-2 py-0.5 text-[10px] font-semibold text-rose-300 ring-1 ring-rose-500/40">
            {pt.severity}
          </span>
        )}
      </div>
      <div className="space-y-1 tabular-nums">
        <div className="flex justify-between gap-4">
          <span className="text-slate-400">Actual</span>
          <span className="font-mono font-semibold text-cyan-300">{formatCompact(pt.kpi_value)}</span>
        </div>
        {pt.expected_value !== null && (
          <div className="flex justify-between gap-4">
            <span className="text-slate-400">Expected</span>
            <span className="font-mono text-indigo-300">{formatCompact(pt.expected_value)}</span>
          </div>
        )}
        {pt.lower_band !== null && pt.upper_band !== null && (
          <div className="flex justify-between gap-4">
            <span className="text-slate-400">Corridor</span>
            <span className="font-mono text-slate-300">
              {formatCompact(Math.max(0, pt.lower_band))} – {formatCompact(pt.upper_band)}
            </span>
          </div>
        )}
        {pt.z_score !== null && (
          <div className="flex justify-between gap-4 pt-1 border-t border-slate-800/80">
            <span className="text-slate-400">Z-Score</span>
            <span
              className={`font-mono font-semibold ${
                pt.is_anomaly ? 'text-rose-400' : 'text-slate-200'
              }`}
            >
              {pt.z_score >= 0 ? '+' : ''}
              {pt.z_score.toFixed(2)}σ
            </span>
          </div>
        )}
      </div>
    </div>
  )
}

export function TimeSeriesChart({
  points,
  zThreshold,
  selectedTimestamp = null,
  onSelectTimestamp,
}: TimeSeriesChartProps) {
  const [viewMode, setViewMode] = useState<ChartViewMode>('corridor')
  const [windowRange, setWindowRange] = useState<WindowRange>('all')

  const windowedPoints = useMemo(() => {
    if (windowRange === 'all') return points
    const count = Number(windowRange)
    return points.slice(Math.max(0, points.length - count))
  }, [points, windowRange])

  const chartData = useMemo(
    () =>
      windowedPoints.map((p) => ({
        ...p,
        shortTs: p.timestamp.slice(5, 16),
        bandRange:
          p.lower_band !== null && p.upper_band !== null
            ? [Math.max(0, p.lower_band), p.upper_band]
            : null,
        anomalyValue: p.is_anomaly ? p.kpi_value : null,
      })),
    [windowedPoints],
  )

  const selectedShortTs = useMemo(() => {
    if (!selectedTimestamp) return null
    const match = chartData.find((p) => p.timestamp === selectedTimestamp)
    return match ? match.shortTs : null
  }, [chartData, selectedTimestamp])

  return (
    <div className="flex h-full flex-col rounded-2xl border border-slate-800/90 bg-slate-900/60 p-5 shadow-lg backdrop-blur-sm">
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <h2 className="text-base font-semibold text-white">
              {viewMode === 'corridor'
                ? `KPI Time-Series & ±${zThreshold}σ Seasonal Corridor`
                : `Normalized Z-Score Residual (±${zThreshold}σ)`}
            </h2>
            {selectedTimestamp && (
              <button
                type="button"
                onClick={() => onSelectTimestamp?.(null)}
                className="rounded-full bg-rose-500/15 px-2 py-0.5 font-mono text-[10px] font-medium text-rose-300 ring-1 ring-rose-500/30 hover:bg-rose-500/25"
              >
                Pinned: {selectedTimestamp.slice(5, 16)} ×
              </button>
            )}
          </div>
          <p className="mt-0.5 text-xs text-slate-400">
            {viewMode === 'corridor'
              ? 'Actual KPI vs. Holt-Winters expected baseline · Drag brush below to zoom'
              : 'Standardized residuals relative to dynamic seasonal threshold'}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {/* Window Range Selector */}
          <div className="flex items-center rounded-lg border border-slate-700/80 bg-slate-950/70 p-0.5 text-[11px]">
            {(
              [
                { id: 'all', label: 'All' },
                { id: '72', label: '72h' },
                { id: '24', label: '24h' },
              ] as const
            ).map((w) => (
              <button
                key={w.id}
                type="button"
                onClick={() => setWindowRange(w.id)}
                className={`rounded-md px-2 py-1 font-medium transition ${
                  windowRange === w.id
                    ? 'bg-slate-800 text-white'
                    : 'text-slate-400 hover:text-slate-200'
                }`}
              >
                {w.label}
              </button>
            ))}
          </div>

          {/* Chart Mode Toggle */}
          <div className="flex items-center rounded-lg border border-slate-700/80 bg-slate-950/70 p-0.5 text-[11px]">
            <button
              type="button"
              onClick={() => setViewMode('corridor')}
              className={`rounded-md px-2.5 py-1 font-semibold transition ${
                viewMode === 'corridor'
                  ? 'bg-cyan-500/20 text-cyan-300 ring-1 ring-cyan-500/30'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              Corridor
            </button>
            <button
              type="button"
              onClick={() => setViewMode('zscore')}
              className={`rounded-md px-2.5 py-1 font-semibold transition ${
                viewMode === 'zscore'
                  ? 'bg-indigo-500/20 text-indigo-300 ring-1 ring-indigo-500/30'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              Z-Score
            </button>
          </div>
        </div>
      </div>

      {/* Legend */}
      <div className="mb-3 flex flex-wrap items-center gap-4 text-[11px] text-slate-300">
        {viewMode === 'corridor' ? (
          <>
            <span className="flex items-center gap-1.5">
              <span className="h-2 w-2 rounded-full bg-cyan-400" /> Actual
            </span>
            <span className="flex items-center gap-1.5">
              <span className="h-2 w-2 rounded-full bg-indigo-400" /> Expected
            </span>
            <span className="flex items-center gap-1.5">
              <span className="h-2.5 w-3 rounded-sm bg-indigo-500/30 ring-1 ring-indigo-400/40" /> ±{zThreshold}σ Band
            </span>
            <span className="flex items-center gap-1.5">
              <span className="h-2 w-2 rounded-full bg-rose-500 ring-2 ring-rose-500/30" /> Anomaly
            </span>
          </>
        ) : (
          <>
            <span className="flex items-center gap-1.5">
              <span className="h-2 w-2 rounded-full bg-cyan-400" /> Z-Score (σ)
            </span>
            <span className="flex items-center gap-1.5">
              <span className="h-0.5 w-3 bg-rose-400" /> Threshold (±{zThreshold}σ)
            </span>
          </>
        )}
      </div>

      <div className="h-[340px] w-full">
        <ResponsiveContainer width="100%" height="100%">
          {viewMode === 'corridor' ? (
            <ComposedChart
              data={chartData}
              margin={{ top: 8, right: 16, left: 4, bottom: 4 }}
              onClick={(state) => {
                const payload = state?.activePayload?.[0]?.payload as TimeSeriesPoint | undefined
                if (payload?.is_anomaly && onSelectTimestamp) {
                  onSelectTimestamp(
                    selectedTimestamp === payload.timestamp ? null : payload.timestamp,
                  )
                }
              }}
            >
              <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" vertical={false} />
              <XAxis
                dataKey="shortTs"
                tick={{ fill: '#94a3b8', fontSize: 11 }}
                minTickGap={30}
                stroke="#334155"
              />
              <YAxis
                tickFormatter={formatCompact}
                tick={{ fill: '#94a3b8', fontSize: 11 }}
                stroke="#334155"
                width={62}
              />
              <Tooltip content={<CustomChartTooltip />} />
              {selectedShortTs && (
                <ReferenceLine
                  x={selectedShortTs}
                  stroke="#fb7185"
                  strokeDasharray="3 3"
                  strokeWidth={1.5}
                />
              )}
              <Area
                type="monotone"
                dataKey="bandRange"
                name={`±${zThreshold}σ Band`}
                stroke="none"
                fill="#6366f1"
                fillOpacity={0.16}
                isAnimationActive={false}
              />
              <Line
                type="monotone"
                dataKey="expected_value"
                name="Expected"
                stroke="#818cf8"
                strokeWidth={1.6}
                strokeDasharray="4 4"
                dot={false}
                isAnimationActive={false}
              />
              <Line
                type="monotone"
                dataKey="kpi_value"
                name="Actual"
                stroke="#22d3ee"
                strokeWidth={2.2}
                dot={false}
                isAnimationActive={false}
              />
              <Line
                type="monotone"
                dataKey="anomalyValue"
                name="Anomaly"
                stroke="none"
                dot={{ r: 5, fill: '#f43f5e', stroke: '#fff', strokeWidth: 1.5 }}
                activeDot={{ r: 7, fill: '#fb7185', stroke: '#fff', strokeWidth: 2 }}
                isAnimationActive={false}
              />
              <Brush
                dataKey="shortTs"
                height={22}
                stroke="#334155"
                fill="#0b1120"
                travellerWidth={8}
              />
            </ComposedChart>
          ) : (
            <ComposedChart data={chartData} margin={{ top: 8, right: 16, left: 4, bottom: 4 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" vertical={false} />
              <XAxis
                dataKey="shortTs"
                tick={{ fill: '#94a3b8', fontSize: 11 }}
                minTickGap={30}
                stroke="#334155"
              />
              <YAxis
                tickFormatter={(v: number) => `${v.toFixed(1)}σ`}
                tick={{ fill: '#94a3b8', fontSize: 11 }}
                stroke="#334155"
                width={54}
              />
              <Tooltip content={<CustomChartTooltip />} />
              <ReferenceLine y={0} stroke="#475569" />
              <ReferenceLine y={zThreshold} stroke="#f43f5e" strokeDasharray="4 4" />
              <ReferenceLine y={-zThreshold} stroke="#f43f5e" strokeDasharray="4 4" />
              {selectedShortTs && (
                <ReferenceLine
                  x={selectedShortTs}
                  stroke="#fb7185"
                  strokeDasharray="3 3"
                  strokeWidth={1.5}
                />
              )}
              <Area
                type="monotone"
                dataKey="z_score"
                name="Z-Score"
                stroke="#22d3ee"
                strokeWidth={2}
                fill="#22d3ee"
                fillOpacity={0.14}
                isAnimationActive={false}
              />
              <Brush
                dataKey="shortTs"
                height={22}
                stroke="#334155"
                fill="#0b1120"
                travellerWidth={8}
              />
            </ComposedChart>
          )}
        </ResponsiveContainer>
      </div>
    </div>
  )
}
