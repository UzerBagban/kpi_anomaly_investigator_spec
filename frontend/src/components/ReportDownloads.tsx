import { FileCode, FileJson, FileSpreadsheet, FileText, Image } from 'lucide-react'

interface ReportDownloadsProps {
  artifacts: Record<string, string>
  slug: string | null
}

const LABELS: Array<{ key: string; label: string; icon: typeof FileText }> = [
  { key: 'html', label: 'Executive HTML', icon: FileCode },
  { key: 'pdf', label: 'Executive PDF', icon: FileSpreadsheet },
  { key: 'md', label: 'Markdown Report', icon: FileText },
  { key: 'audit', label: 'Audit JSON', icon: FileJson },
  { key: 'timeseries', label: 'Time-Series PNG', icon: Image },
  { key: 'pareto', label: 'Pareto PNG', icon: Image },
]

export function ReportDownloads({ artifacts, slug }: ReportDownloadsProps) {
  const available = LABELS.filter((item) => Boolean(artifacts[item.key]))
  if (available.length === 0) return null

  return (
    <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5 shadow-lg">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="text-base font-semibold text-white">Generated Post-Mortem Artifacts</h2>
          <p className="text-xs text-slate-400">
            Incident slug: <span className="font-mono text-slate-200">{slug}</span>
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {available.map(({ key, label, icon: Icon }) => (
            <a
              key={key}
              href={artifacts[key]}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800/80 px-3 py-1.5 text-xs font-medium text-slate-200 transition hover:border-cyan-500/50 hover:bg-slate-800 hover:text-cyan-300"
            >
              <Icon className="h-3.5 w-3.5 text-cyan-400" />
              {label}
            </a>
          ))}
        </div>
      </div>
    </section>
  )
}
