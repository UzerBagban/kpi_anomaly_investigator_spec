import { useState } from 'react'
import { Eye, EyeOff, FileCode, FileJson, FileSpreadsheet, FileText, Image } from 'lucide-react'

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
  const [showPreview, setShowPreview] = useState(false)
  const available = LABELS.filter((item) => Boolean(artifacts[item.key]))
  const htmlUrl = artifacts.html

  if (available.length === 0) return null

  return (
    <section className="rounded-2xl border border-slate-800/90 bg-slate-900/60 p-5 shadow-lg backdrop-blur-sm">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="text-base font-semibold text-white">Generated Post-Mortem Artifacts</h2>
          <p className="text-xs text-slate-400">
            Incident slug: <span className="font-mono text-slate-200">{slug}</span>
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {htmlUrl && (
            <button
              type="button"
              onClick={() => setShowPreview((prev) => !prev)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-500/40 bg-indigo-500/15 px-3 py-1.5 text-xs font-semibold text-indigo-200 transition hover:bg-indigo-500/25"
            >
              {showPreview ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
              {showPreview ? 'Hide Report Preview' : 'Preview Executive Report'}
            </button>
          )}
          {available.map(({ key, label, icon: Icon }) => (
            <a
              key={key}
              href={artifacts[key]}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700/80 bg-slate-800/80 px-3 py-1.5 text-xs font-medium text-slate-200 transition hover:border-cyan-500/50 hover:bg-slate-800 hover:text-cyan-300"
            >
              <Icon className="h-3.5 w-3.5 text-cyan-400" />
              {label}
            </a>
          ))}
        </div>
      </div>

      {showPreview && htmlUrl && (
        <div className="mt-4 overflow-hidden rounded-xl border border-slate-700/80 bg-white">
          <iframe
            title="Executive Post-Mortem Preview"
            src={htmlUrl}
            sandbox=""
            className="h-[540px] w-full border-0"
          />
        </div>
      )}
    </section>
  )
}
