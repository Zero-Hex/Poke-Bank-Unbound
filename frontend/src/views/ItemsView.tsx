import { useState, useEffect, useMemo } from 'react'
import { listItems, type BagItem } from '../api/client'

// Read-only viewer for the held-item bag: the regular Items pocket and the Berry
// pouch — the items a Pokémon can be given to hold.
export function ItemsView() {
  const [items, setItems] = useState<BagItem[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [search, setSearch] = useState('')
  const [sort, setSort] = useState<'default' | 'name' | 'qty'>('default')
  const [pocket, setPocket] = useState<'all' | 'main' | 'berry'>('all')

  useEffect(() => {
    listItems()
      .then(setItems)
      .catch(e => setError((e as Error).message || 'Failed to load items'))
      .finally(() => setLoading(false))
  }, [])

  const hasBerries = useMemo(() => items.some(i => i.pocket === 'berry'), [items])

  const shown = useMemo(() => {
    const q = search.toLowerCase().trim()
    let list = items.filter(i =>
      (pocket === 'all' || (i.pocket ?? 'main') === pocket) &&
      (!q || i.name.toLowerCase().includes(q)))
    if (sort === 'name') list = [...list].sort((a, b) => a.name.localeCompare(b.name))
    else if (sort === 'qty') list = [...list].sort((a, b) => b.qty - a.qty || a.name.localeCompare(b.name))
    return list
  }, [items, search, sort, pocket])

  const total = items.reduce((n, i) => n + i.qty, 0)

  return (
    <div className="flex-1 flex flex-col min-h-0 bg-slate-950">
      <div className="flex items-center gap-3 px-4 py-2 border-b border-slate-700 bg-slate-900 flex-none">
        <h1 className="text-sm font-bold text-white">Items</h1>
        {hasBerries && (
          <div className="flex gap-0.5">
            {(['all', 'main', 'berry'] as const).map(p => (
              <button
                key={p}
                className={`px-2 py-1 rounded text-xs font-semibold border transition-colors ${pocket === p ? 'bg-blue-700 border-blue-500 text-white' : 'bg-slate-700 border-slate-600 text-slate-300 hover:bg-slate-600'}`}
                onClick={() => setPocket(p)}
              >
                {p === 'all' ? 'All' : p === 'main' ? 'Items' : '🍓 Berries'}
              </button>
            ))}
          </div>
        )}
        <input
          className="bg-slate-800 border border-slate-600 rounded px-2 py-1 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-blue-500 flex-1 max-w-md"
          placeholder="Search items…"
          value={search}
          onChange={e => setSearch(e.target.value)}
        />
        <span className="text-[10px] text-slate-500">Sort</span>
        {(['default', 'name', 'qty'] as const).map(s => (
          <button
            key={s}
            className={`px-2 py-1 rounded text-xs font-semibold border transition-colors ${sort === s ? 'bg-blue-700 border-blue-500 text-white' : 'bg-slate-700 border-slate-600 text-slate-300 hover:bg-slate-600'}`}
            onClick={() => setSort(s)}
          >
            {s === 'default' ? 'Bag' : s === 'name' ? 'Name' : 'Qty'}
          </button>
        ))}
        <span className="text-xs text-slate-500 ml-auto">
          {shown.length} of {items.length} kinds · {total} total
        </span>
      </div>

      <div className="flex-1 overflow-auto p-3">
        {loading ? (
          <div className="text-slate-400 text-sm p-8 text-center">Loading…</div>
        ) : error ? (
          <div className="text-red-400 text-sm p-8 text-center">{error}</div>
        ) : shown.length === 0 ? (
          <div className="text-slate-500 text-sm p-8 text-center">
            {items.length === 0 ? 'No items found.' : 'No items match your search.'}
          </div>
        ) : (
          <div className="grid gap-1" style={{ gridTemplateColumns: 'repeat(auto-fill, minmax(220px, 1fr))' }}>
            {shown.map(i => (
              <div
                key={i.id}
                className="flex items-center gap-2 px-3 py-1.5 rounded bg-slate-800 border border-slate-700 text-sm"
              >
                {i.icon ? (
                  <img src={i.icon} alt="" className="w-6 h-6 flex-none object-contain" loading="lazy" />
                ) : (
                  <span className="w-6 h-6 flex-none" />
                )}
                <span className="text-slate-200 truncate" title={i.name}>{i.name}</span>
                <span className="text-slate-400 font-mono flex-none ml-auto">×{i.qty}</span>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
