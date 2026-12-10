import { useCallback, useEffect, useRef, useState } from 'react'
import {
  fetchHealth,
  fetchMetrics,
  invalidateCache,
  runInvestigation,
} from './api/client'
import { AnomalyTable } from './components/AnomalyTable'
import { DimensionTable } from './components/DimensionTable'
import { HeaderBar } from './components/HeaderBar'
import { KpiSummaryCards } from './components/KpiSummaryCards'
import { ParetoChart } from './components/ParetoChart'
import { ReportDownloads } from './components/ReportDownloads'
import { TimeSeriesChart } from './components/TimeSeriesChart'
import type {
  HealthStatus,
  InvestigationResponse,
  MetricSummary,
} from './types/kpi'

export function App() {
  const [health, setHealth] = useState<HealthStatus | null>(null)
  const [metrics, setMetrics] = useState<MetricSummary[]>([])
  const [selectedMetric, setSelectedMetric] = useState<string>('web_request_volume')
  const [zThreshold, setZThreshold] = useState<number>(2.5)
  const [seasonal, setSeasonal] = useState<'add' | 'mul'>('add')
  const [data, setData] = useState<InvestigationResponse | null>(null)
  const [loading, setLoading] = useState<boolean>(true)
  const [error, setError] = useState<string | null>(null)
  const [selectedTimestamp, setSelectedTimestamp] = useState<string | null>(null)
  const [selectedSliceKey, setSelectedSliceKey] = useState<string | null>(null)
  const abortRef = useRef<AbortController | null>(null)
  const requestSeqRef = useRef<number>(0)

  const loadInvestigation = useCallback(
    async (metricId: string, z: number, mode: 'add' | 'mul', refresh = false) => {
      abortRef.current?.abort()
      const controller = new AbortController()
      abortRef.current = controller
      const seq = ++requestSeqRef.current

      setLoading(true)
      setError(null)
      setSelectedTimestamp(null)
      setSelectedSliceKey(null)
      try {
        const res = await runInvestigation({
          metricId,
          zThreshold: z,
          seasonal: mode,
          refresh,
          signal: controller.signal,
        })
        if (seq !== requestSeqRef.current) return
        setData(res)
        const h = await fetchHealth()
        if (seq === requestSeqRef.current) {
          setHealth(h)
        }
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') return
        if (seq !== requestSeqRef.current) return
        setError(err instanceof Error ? err.message : 'Failed to load KPI investigation')
      } finally {
        if (seq === requestSeqRef.current) {
          setLoading(false)
        }
      }
    },
    [],
  )

  useEffect(() => {
    let active = true
    ;(async () => {
      try {
        const [h, mList] = await Promise.all([fetchHealth(), fetchMetrics()])
        if (!active) return
        setHealth(h)
        setMetrics(mList)
        const initial = mList[0]?.metric_id ?? 'web_request_volume'
        setSelectedMetric(initial)
        await loadInvestigation(initial, 2.5, 'add', false)
      } catch (err) {
        if (!active) return
        setError(err instanceof Error ? err.message : 'Failed to initialize dashboard')
        setLoading(false)
      }
    })()
    return () => {
      active = false
    }
  }, [loadInvestigation])

  const handleSelectMetric = (metricId: string) => {
    setSelectedMetric(metricId)
    void loadInvestigation(metricId, zThreshold, seasonal, false)
  }

  const handleChangeZ = (z: number) => {
    setZThreshold(z)
    void loadInvestigation(selectedMetric, z, seasonal, false)
  }

  const handleChangeSeasonal = (mode: 'add' | 'mul') => {
    setSeasonal(mode)
    void loadInvestigation(selectedMetric, zThreshold, mode, false)
  }

  const handleInvalidate = async () => {
    try {
      await invalidateCache()
      await loadInvestigation(selectedMetric, zThreshold, seasonal, true)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to invalidate cache')
    }
  }

  return (
    <div className="min-h-screen pb-12">
      <HeaderBar
        metrics={metrics}
        selectedMetric={selectedMetric}
        onSelectMetric={handleSelectMetric}
        zThreshold={zThreshold}
        onChangeZThreshold={handleChangeZ}
        seasonal={seasonal}
        onChangeSeasonal={handleChangeSeasonal}
        loading={loading}
        onRefresh={() => void loadInvestigation(selectedMetric, zThreshold, seasonal, true)}
        onInvalidateCache={() => void handleInvalidate()}
        health={health}
        cacheHit={data?.cache_hit ?? null}
        cacheBackend={data?.cache_backend ?? null}
        durationSeconds={data?.duration_seconds ?? null}
      />

      <main className="mx-auto mt-6 flex max-w-[1440px] flex-col gap-6 px-4 sm:px-6">
        {error && (
          <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-sm text-rose-200">
            {error}
          </div>
        )}

        {!data && loading && (
          <div className="flex h-64 items-center justify-center rounded-2xl border border-slate-800 bg-slate-900/50 text-sm text-slate-400">
            Running Holt-Winters detection &amp; dimensional drill-down...
          </div>
        )}

        {data && (
          <>
            <KpiSummaryCards data={data} />

            <div className="grid grid-cols-1 gap-6 xl:grid-cols-3">
              <div className="xl:col-span-2">
                <TimeSeriesChart
                  points={data.time_series}
                  zThreshold={data.z_threshold}
                  selectedTimestamp={selectedTimestamp}
                  onSelectTimestamp={setSelectedTimestamp}
                />
              </div>
              <div>
                <ParetoChart
                  slices={data.slices}
                  selectedSliceKey={selectedSliceKey}
                  onSelectSlice={setSelectedSliceKey}
                />
              </div>
            </div>

            <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
              <AnomalyTable
                anomalies={data.anomalies}
                selectedTimestamp={selectedTimestamp}
                onSelectTimestamp={setSelectedTimestamp}
              />
              <DimensionTable
                slices={data.slices}
                selectedSliceKey={selectedSliceKey}
                onSelectSlice={setSelectedSliceKey}
              />
            </div>

            <ReportDownloads artifacts={data.artifacts} slug={data.slug} />
          </>
        )}
      </main>
    </div>
  )
}

export default App
