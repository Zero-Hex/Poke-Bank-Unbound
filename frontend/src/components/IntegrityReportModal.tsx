import { useState } from 'react'
import { toastSuccess, toastError } from '../lib/toast'

const ISSUE_URL = 'https://github.com/Zero-Hex/Poke-Bank-Unbound/issues/new'

// Shown when the pre-download integrity check refuses to produce a broken save.
// The save was NOT written and the user's original is safe — this surfaces a
// copy-pasteable report to file a bug, with an escape hatch to download anyway.
export function IntegrityReportModal({ message, report, onDownloadAnyway, onClose }: {
  message: string
  report: string
  onDownloadAnyway: () => void
  onClose: () => void
}) {
  const [copied, setCopied] = useState(false)

  async function copy() {
    try {
      await navigator.clipboard.writeText(report)
      setCopied(true)
      toastSuccess('Report copied — paste it into a GitHub issue')
      setTimeout(() => setCopied(false), 2000)
    } catch {
      toastError('Could not copy — select the text and copy manually')
    }
  }

  return (
    <div className="fixed inset-0 z-[95] bg-black/60 flex items-center justify-center p-4" onClick={onClose}>
      <div className="w-[40rem] max-w-full bg-slate-900 border border-rose-700/60 rounded-xl shadow-2xl flex flex-col max-h-[85vh]" onClick={e => e.stopPropagation()}>
        <div className="px-4 py-3 border-b border-slate-700">
          <div className="flex items-center gap-2 text-rose-300 font-semibold">
            <span>⚠</span> Save not produced — integrity check failed
          </div>
          <p className="text-xs text-slate-400 mt-1">{message}</p>
          <p className="text-xs text-slate-500 mt-1">
            This is a bug in the tool, not your save. Copy the report below into a{' '}
            <a href={ISSUE_URL} target="_blank" rel="noreferrer" className="text-blue-400 hover:text-blue-300 underline">GitHub issue</a>{' '}
            so it can be fixed.
          </p>
        </div>

        <pre className="flex-1 overflow-auto m-3 p-3 bg-slate-950 border border-slate-800 rounded text-[11px] text-slate-300 whitespace-pre-wrap leading-snug select-all">
{report}
        </pre>

        <div className="flex items-center gap-2 px-4 py-3 border-t border-slate-700">
          <button
            className="px-3 py-1.5 rounded text-xs font-semibold bg-blue-700 hover:bg-blue-600 text-white"
            onClick={copy}
          >
            {copied ? 'Copied ✓' : 'Copy for GitHub issue'}
          </button>
          <a
            className="px-3 py-1.5 rounded text-xs bg-slate-700 hover:bg-slate-600 text-slate-200 border border-slate-600"
            href={ISSUE_URL} target="_blank" rel="noreferrer"
          >
            Open GitHub issues ↗
          </a>
          <div className="flex-1" />
          <button
            className="px-3 py-1.5 rounded text-xs text-rose-300 hover:text-rose-200"
            onClick={onDownloadAnyway}
            title="Not recommended — the file may be rejected by the game"
          >
            Download anyway
          </button>
          <button
            className="px-3 py-1.5 rounded text-xs bg-slate-800 hover:bg-slate-700 text-slate-300 border border-slate-700"
            onClick={onClose}
          >
            Close
          </button>
        </div>
      </div>
    </div>
  )
}
