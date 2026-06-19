import { useEffect, useRef, useState } from 'react'
import { searchMons, type SearchResult } from '../api/client'
import { Sprite } from './Sprite'

function locationLabel(r: SearchResult): string {
  if (r.area === 'party') return 'Party'
  if (r.area === 'vault') return `${r.boxName} · Slot ${r.slot}`
  if (r.area === 'preset') return `Preset · Slot ${r.slot}`
  return `${r.boxName} · Slot ${r.slot}`
}

const AREA_CHIP: Record<SearchResult['area'], string> = {
  party:  'bg-emerald-900/60 text-emerald-200 border-emerald-700/60',
  box:    'bg-blue-900/60 text-blue-200 border-blue-700/60',
  preset: 'bg-indigo-900/60 text-indigo-200 border-indigo-700/60',
  vault:  'bg-purple-900/60 text-purple-200 border-purple-700/60',
}

// Find any Pokémon across the party, every PC box, the preset box, and the vault.
export function SearchOverlay({ onClose, onJump }: {
  onClose: () => void
  onJump: (r: SearchResult) => void
}) {
  const [q, setQ] = useState('')
  const [results, setResults] = useState<SearchResult[]>([])
  const [busy, setBusy] = useState(false)
  const inputRef = useRef<HTMLInputElement>(null)

  useEffect(() => { inputRef.current?.focus() }, [])

  // Debounced search.
  useEffect(() => {
    const term = q.trim()
    if (!term) { setResults([]); setBusy(false); return }
    setBusy(true)
    const t = setTimeout(() => {
      searchMons(term).then(r => setResults(r)).catch(() => setResults([])).finally(() => setBusy(false))
    }, 180)
    return () => clearTimeout(t)
  }, [q])

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === 'Escape') onClose()
      if (e.key === 'Enter' && results.length > 0) onJump(results[0])
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [results, onClose, onJump])

  return (
    <div className="fixed inset-0 z-[90] bg-black/50 flex items-start justify-center pt-24" onClick={onClose}>
      <div className="w-[32rem] max-w-[calc(100vw-2rem)] bg-slate-900 border border-slate-700 rounded-xl shadow-2xl overflow-hidden" onClick={e => e.stopPropagation()}>
        <div className="flex items-center gap-2 px-3 py-2 border-b border-slate-700">
          <span className="text-slate-500">🔍</span>
          <input
            ref={inputRef}
            className="flex-1 bg-transparent text-white placeholder-slate-500 text-sm focus:outline-none"
            placeholder="Find a Pokémon anywhere — name or nickname…"
            value={q}
            onChange={e => setQ(e.target.value)}
          />
          <kbd className="text-[10px] text-slate-500 border border-slate-700 rounded px-1">Esc</kbd>
        </div>

        <div className="max-h-80 overflow-auto">
          {q.trim() && !busy && results.length === 0 && (
            <div className="px-3 py-6 text-center text-slate-500 text-sm">No Pokémon found.</div>
          )}
          {results.map((r, i) => (
            <button
              key={`${r.area}-${r.box}-${r.slot}-${r.mon.pid}-${i}`}
              className="flex items-center gap-2 w-full px-3 py-1.5 text-left hover:bg-slate-800 border-b border-slate-800/60"
              onClick={() => onJump(r)}
            >
              <Sprite speciesId={r.mon.species} shiny={r.mon.shiny} size={32} />
              <div className="flex-1 min-w-0">
                <div className="text-sm text-slate-100 truncate">
                  {r.mon.shiny && <span className="text-yellow-400">★ </span>}
                  {r.mon.nick && r.mon.nick !== r.mon.name ? `${r.mon.nick} (${r.mon.name})` : r.mon.name}
                  <span className="text-slate-500 text-xs"> · Lv.{r.mon.level}</span>
                </div>
                {r.mon.item && <div className="text-[10px] text-slate-500 truncate">@ {r.mon.item}</div>}
              </div>
              <span className={`flex-none text-[10px] px-1.5 py-0.5 rounded border ${AREA_CHIP[r.area]}`}>
                {locationLabel(r)}
              </span>
            </button>
          ))}
          {results.length >= 200 && (
            <div className="px-3 py-2 text-center text-[10px] text-slate-600">Showing the first 200 matches — refine your search.</div>
          )}
        </div>
      </div>
    </div>
  )
}
