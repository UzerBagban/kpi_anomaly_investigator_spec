import {
  Area,
  CartesianGrid,
  ComposedChart,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import type { TimeSeriesPoint } from '../types/kpi'

interface TimeSeriesChartProps {
  points: TimeSeriesPoint[]
  zThreshold: number
}

function formatCompact(val: number): string {
  if (Math.abs(val) >= 1_000_000_000) return `${(val / 1_000_000_000).toFixed(2)}B`
  if (Math.abs(val) >= 1_000_000) return `${(val / 1_000_000).toFixed(2)}M`
  if (Math.abs(val) >= 1_000) return `${(val / 1_000).toFixed(1)}K`
  return val.toFixed(0)
}

export function TimeSeriesChart({ points, zThreshold }: TimeSeriesChartProps) {
  const chartData = points.map((p) => ({
    ...p,
    shortTs: p.timestamp.slice(5, 16),
    bandRange:
      p.lower_band !== null && p.upper_band !== null
        ? [Math.max(0, p.lower_band), p.upper_band]
        : null,
    anomalyValue: p.is_anomaly ? p.kpi_value : null,
  }))

  return (
    <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5 shadow-lg">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-base font-semibold text-white">
            KPI Time-Series &amp; ±{zThreshold}σ Seasonal Corridor
          </h2>
          <p className="text-xs text-slate-400">
            Actual KPI vs. Holt-Winters expected baseline with flagged anomaly points
          </p>
        </div>
        <div className="flex items-center gap-4 text-xs text-slate-300">
          <span className="flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-full bg-cyan-400" /> Actual
          </span>
          <span className="flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-full bg-indigo-400" /> Expected
          </span>
          <span className="flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-full bg-rose-500" /> Anomaly
          </span>
        </div>
      </div>

      <div className="h-80 w-full">
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={chartData} margin={{ top: 10, right: 16, left: 4, bottom: 0 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
            <XAxis
              dataKey="shortTs"
              tick={{ fill: '#94a3b8', fontSize: 11 }}
              minTickGap={28}
              stroke="#334155"
            />
            <YAxis
              tickFormatter={formatCompact}
              tick={{ fill: '#94a3b8', fontSize: 11 }}
              stroke="#334155"
              width={64}
            />
            <Tooltip
              contentStyle={{
                backgroundColor: '#0f172a',
                borderColor: '#334155',
                borderRadius: '0.75rem',
                fontSize: '12px',
              }}
              formatter={(value: unknown, name: string) => {
                if (Array.isArray(value)) {
                  return [`${formatCompact(Number(value[0]))} – ${formatCompact(Number(value[1]))}`, 'Corridor']
                }
                if (typeof value === 'number') {
                  return [formatCompact(value), name]
                }
                return [String(value), name]
              }}
            />
            <Area
              type="monotone"
              dataKey="bandRange"
              name={`±${zThreshold}σ Band`}
              stroke="none"
              fill="#6366f1"
              fillOpacity={0.14}
              isAnimationActive={false}
            />
            <Line
              type="monotone"
              dataKey="expected_value"
              name="Expected"
              stroke="#818cf8"
              strokeWidth={1.75}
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
              activeDot={{ r: 7 }}
              isAnimationActive={false}
            />
          </ComposedChart>
        </ResponsiveContainer>
      </div>
    </div>
  )
}
