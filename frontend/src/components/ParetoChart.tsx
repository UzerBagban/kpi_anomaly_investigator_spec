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
}

const BAR_COLORS = ['#22d3ee', '#38bdf8', '#60a5fa', '#818cf8', '#a78bfa', '#c084fc']

export function ParetoChart({ slices }: ParetoChartProps) {
  const data = slices.slice(0, 8).map((s) => ({
    label: `${s.dimension_name}=${s.dimension_value}`,
    sharePct: Number((s.variance_contribution_score * 100).toFixed(2)),
    delta: s.delta,
    volume: s.volume,
  }))

  return (
    <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5 shadow-lg">
      <div className="mb-4">
        <h2 className="text-base font-semibold text-white">
          Dimensional Variance Pareto
        </h2>
        <p className="text-xs text-slate-400">
          Top contributors ranked by weighted variance contribution share (%)
        </p>
      </div>

      {data.length === 0 ? (
        <div className="flex h-80 items-center justify-center text-sm text-slate-500">
          No dimensional slices available for this metric.
        </div>
      ) : (
        <div className="h-80 w-full">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart
              data={data}
              layout="vertical"
              margin={{ top: 4, right: 20, left: 16, bottom: 4 }}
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
                contentStyle={{
                  backgroundColor: '#0f172a',
                  borderColor: '#334155',
                  borderRadius: '0.75rem',
                  fontSize: '12px',
                }}
                formatter={(val: unknown) => [`${val}%`, 'Variance Share']}
              />
              <Bar dataKey="sharePct" radius={[0, 6, 6, 0]} isAnimationActive={false}>
                {data.map((_, idx) => (
                  <Cell key={idx} fill={BAR_COLORS[idx % BAR_COLORS.length]} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
    </div>
  )
}
