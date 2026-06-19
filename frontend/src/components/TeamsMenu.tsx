import { useState, useEffect, useRef } from 'react'
import type { SaveData, Pokemon } from '../types/pokemon'
import { teamList, teamSave, teamLoad, teamDelete, type Teams } from '../api/client'

// Compact toolbar dropdown for saving/loading party "teams" (PID presets).
// Loading rearranges existing Pokémon into the party — no cloning.
export function TeamsMenu({ party, onLoaded }: {
  party: (Pokemon | null)[]
  onLoaded: (save: SaveData) => void
}) {
  const [open, setOpen] = useState(false)
  const [teams, setTeams] = useState<Teams>({})
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const ref = useRef<HTMLDivElement>(null)

  const partyCount = party.filter(Boolean).length

  useEffect(() => {
    if (open) teamList().then(setTeams).catch(() => {})
  }, [open])

  useEffect(() => {
    function onClick(e: MouseEvent) {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false)
    }
    if (open) document.addEventListener('mousedown', onClick)
    return () => document.removeEventListener('mousedown', onClick)
  }, [open])

  async function save() {
    const n = name.trim()
    if (!n || busy) return
    setBusy(true); setNotice('')
    try {
      setTeams(await teamSave(n))
      setName('')
    } catch (e) { setNotice((e as Error).message) }
    finally { setBusy(false) }
  }

  async function load(n: string) {
    if (busy) return
    setBusy(true); setNotice('')
    try {
      const { save, missing, item_warnings } = await teamLoad(n)
      onLoaded(save)
      const parts: string[] = [`Loaded “${n}”.`]
      if (missing.length) parts.push(`Not found: ${missing.join(', ')}.`)
      if (item_warnings?.length) parts.push(`Items: ${item_warnings.join('; ')}.`)
      setNotice(parts.join(' '))
    } catch (e) { setNotice((e as Error).message) }
    finally { setBusy(false) }
  }

  async function remove(n: string) {
    if (busy) return
    setBusy(true)
    try { setTeams(await teamDelete(n)) } catch { /* ignore */ }
    finally { setBusy(false) }
  }

  const names = Object.keys(teams)

  return (
    <div className="relative" ref={ref}>
      <button
        className="px-2 py-1 rounded text-xs font-semibold border bg-slate-700 border-slate-600 text-slate-300 hover:bg-slate-600 transition-colors"
        onClick={() => setOpen(o => !o)}
        title="Save and load party teams"
      >
        Teams ▾
      </button>
      {open && (
        <div className="absolute right-0 mt-1 w-64 z-50 bg-slate-800 border border-slate-600 rounded-lg shadow-xl p-2 text-xs">
          <div className="flex gap-1 mb-2">
            <input
              className="flex-1 bg-slate-900 border border-slate-600 rounded px-2 py-1 text-white placeholder-slate-500 focus:outline-none focus:border-blue-500"
              placeholder="Name this party…"
              value={name}
              onChange={e => setName(e.target.value)}
              onKeyDown={e => { if (e.key === 'Enter') save() }}
            />
            <button
              className="px-2 py-1 rounded bg-blue-700 border border-blue-500 text-white hover:bg-blue-600 disabled:opacity-40"
              onClick={save}
              disabled={busy || !name.trim() || partyCount === 0}
            >
              Save
            </button>
          </div>

          {names.length === 0 ? (
            <div className="text-slate-500 px-1 py-2 text-center">No saved teams yet.</div>
          ) : (
            <div className="max-h-56 overflow-auto">
              {names.map(n => (
                <div key={n} className="flex items-center gap-1 px-1 py-1 rounded hover:bg-slate-700">
                  <span className="flex-1 truncate text-slate-200" title={n}>{n}</span>
                  <span className="text-slate-500">{teams[n].length}</span>
                  <button
                    className="px-2 py-0.5 rounded bg-slate-600 border border-slate-500 text-white hover:bg-slate-500 disabled:opacity-40"
                    onClick={() => load(n)}
                    disabled={busy}
                  >
                    Load
                  </button>
                  <button
                    className="px-1.5 text-slate-500 hover:text-red-400"
                    onClick={() => remove(n)}
                    disabled={busy}
                    title={`Delete “${n}”`}
                  >
                    ×
                  </button>
                </div>
              ))}
            </div>
          )}

          {notice && <div className="mt-2 px-1 text-amber-300">{notice}</div>}
          <div className="mt-2 px-1 text-[10px] text-slate-500">
            Loading swaps these Pokémon into your party — nothing is copied. Saved
            held items are restored from your bag (see Settings).
          </div>
        </div>
      )}
    </div>
  )
}
