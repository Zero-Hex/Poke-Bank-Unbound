import { useEffect, useState } from 'react'
import { listBackups, diffBackup, type BackupEntry, type SaveDiff, type DiffSideInfo } from '../api/client'
import { confirmDialog } from '../lib/confirm'

// Save time machine: browse the automatic (save + vault) backups as a timeline,
// diff any point against the current working state (or another backup), and
// restore. Read-only except restore, which is the existing backup-load flow.
export function TimeMachineModal({ onClose, onRestore }: {
  onClose: () => void
  onRestore: (file: string) => void
}) {
  const [backups, setBackups] = useState<BackupEntry[]>([])
  const [selected, setSelected] = useState<string | null>(null)
  const [compareTo, setCompareTo] = useState<string>('current')
  const [info, setInfo] = useState<{ a: DiffSideInfo; b: DiffSideInfo } | null>(null)
  const [diff, setDiff] = useState<SaveDiff | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    listBackups().then(bs => {
      setBackups(bs)
      if (bs.length > 0) setSelected(bs[0].file)
    }).catch(() => setError('Could not list backups'))
  }, [])

  useEffect(() => {
    if (!selected) return
    setBusy(true); setError(''); setDiff(null)
    diffBackup(selected, compareTo)
      .then(r => { setDiff(r.diff); setInfo({ a: r.a, b: r.b }) })
      .catch(e => setError((e as Error).message))
      .finally(() => setBusy(false))
  }, [selected, compareTo])

  useEffect(() => {
    function onKey(e: KeyboardEvent) { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  async function handleRestore() {
    if (!selected) return
    if (!(await confirmDialog(
      'Restore this backup? Your save AND vault rewind to that point; current unsaved work is discarded.',
      { title: 'Restore backup', confirmLabel: 'Restore', danger: true }))) return
    onRestore(selected)
  }

  const empty = diff && !diff.added.length && !diff.removed.length && !diff.moved.length
    && !diff.item_changes.length && !diff.level_changes.length && !diff.bag.length
    && !diff.box_renames.length && !diff.trainer.length

  return (
    <div className="fixed inset-0 z-[92] bg-black/60 flex items-center justify-center p-4" onClick={onClose}>
      <div className="w-[52rem] max-w-full h-[80vh] bg-slate-900 border border-slate-700 rounded-xl shadow-2xl flex overflow-hidden" onClick={e => e.stopPropagation()}>

        {/* Timeline */}
        <div className="w-60 flex-none border-r border-slate-700 flex flex-col">
          <div className="px-3 py-2 border-b border-slate-700">
            <div className="text-white font-semibold text-sm">🕰 Save History</div>
            <div className="text-[10px] text-slate-500">Backups are kept automatically on every load.</div>
          </div>
          <div className="flex-1 overflow-auto">
            {backups.length === 0 && (
              <div className="p-3 text-xs text-slate-500">No backups yet.</div>
            )}
            {backups.map(b => (
              <button
                key={b.file}
                className={`block w-full text-left px-3 py-2 border-b border-slate-800 hover:bg-slate-800 ${selected === b.file ? 'bg-slate-800 border-l-2 border-l-blue-500' : ''}`}
                onClick={() => setSelected(b.file)}
                title={b.file}
              >
                <div className="text-xs text-slate-200 truncate">{labelFor(b.file)}</div>
                <div className="text-[10px] text-slate-500">{timeAgo(b.mtime)}</div>
              </button>
            ))}
          </div>
        </div>

        {/* Diff panel */}
        <div className="flex-1 flex flex-col min-w-0">
          <div className="flex items-center gap-2 px-3 py-2 border-b border-slate-700">
            <span className="text-xs text-slate-400 truncate">
              {info ? <>Changes since <span className="text-slate-200">{labelFor(info.a.label)}</span></> : 'Select a backup'}
            </span>
            <div className="flex-1" />
            <select
              className="bg-slate-800 border border-slate-600 rounded px-2 py-1 text-xs text-white focus:outline-none"
              value={compareTo}
              onChange={e => setCompareTo(e.target.value)}
              title="Compare the selected backup against…"
            >
              <option value="current">…vs Current (working)</option>
              {backups.filter(b => b.file !== selected).map(b => (
                <option key={b.file} value={b.file}>…vs {labelFor(b.file)}</option>
              ))}
            </select>
            <button
              className="px-3 py-1 rounded text-xs font-semibold bg-amber-700 hover:bg-amber-600 text-white disabled:opacity-40"
              onClick={handleRestore}
              disabled={!selected}
              title="Rewind save + vault to the selected backup"
            >
              Restore this point
            </button>
            <button className="px-2 py-1 rounded text-xs bg-slate-800 hover:bg-slate-700 text-slate-300 border border-slate-700" onClick={onClose}>
              Close
            </button>
          </div>

          <div className="flex-1 overflow-auto p-3 text-xs">
            {error && <div className="text-red-400">{error}</div>}
            {busy && <div className="text-slate-500 animate-pulse">Comparing…</div>}
            {!busy && empty && <div className="text-slate-500">No differences — these two points are identical.</div>}
            {!busy && diff && !empty && (
              <div className="space-y-4">
                <DiffSection title="Pokémon gained" color="text-emerald-300" items={diff.added.map(m => `${m.shiny ? '★ ' : ''}${m.name} (Lv.${m.level}) — ${m.loc}`)} />
                <DiffSection title="Pokémon lost" color="text-rose-300" items={diff.removed.map(m => `${m.shiny ? '★ ' : ''}${m.name} (Lv.${m.level}) — was ${m.loc}`)} />
                <DiffSection title="Moved" color="text-blue-300" items={diff.moved.map(m => `${m.name}: ${m.from} → ${m.to}`)} />
                <DiffSection title="Held items" color="text-amber-300" items={diff.item_changes.map(c => `${c.name}: ${c.from} → ${c.to}`)} />
                <DiffSection title="Levels" color="text-purple-300" items={diff.level_changes.map(c => `${c.name}: Lv.${c.from} → Lv.${c.to}`)} />
                <DiffSection title="Bag" color="text-slate-300" items={diff.bag.map(c => `${c.name}: ×${c.from} → ×${c.to}`)} />
                <DiffSection title="Box renames" color="text-slate-300" items={diff.box_renames.map(r => `Box ${r.box}: "${r.from}" → "${r.to}"`)} />
                <DiffSection title="Trainer" color="text-slate-300" items={diff.trainer.map(t => `${t.field}: ${t.from} → ${t.to}`)} />
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}

function DiffSection({ title, color, items }: { title: string; color: string; items: string[] }) {
  if (items.length === 0) return null
  return (
    <div>
      <div className={`font-semibold uppercase tracking-wide text-[10px] mb-1 ${color}`}>{title} ({items.length})</div>
      <ul className="space-y-0.5">
        {items.map((s, i) => <li key={i} className="text-slate-200">{s}</li>)}
      </ul>
    </div>
  )
}

// Backup filenames are {trainer}_{tid}_{timestamp}.sav — show "trainer · date".
function labelFor(file: string): string {
  if (file === 'Current (working)') return file
  const m = /^(.+)_(\d+)_(\d{8})-(\d{6})/.exec(file.replace(/\.sav$/, ''))
  if (!m) return file
  const [, name, , d, t] = m
  return `${name} · ${d.slice(0, 4)}-${d.slice(4, 6)}-${d.slice(6, 8)} ${t.slice(0, 2)}:${t.slice(2, 4)}`
}

function timeAgo(mtime: number): string {
  const secs = Math.max(0, Date.now() / 1000 - mtime)
  if (secs < 90) return 'just now'
  if (secs < 3600) return `${Math.round(secs / 60)} min ago`
  if (secs < 86400) return `${Math.round(secs / 3600)} h ago`
  return `${Math.round(secs / 86400)} d ago`
}
