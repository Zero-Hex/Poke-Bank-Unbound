// Shared search + Shiny + Can Evolve / Missing Evo controls used by both the
// Bank and Vault toolbars. Returns a fragment so each view keeps its own
// surrounding toolbar layout (view toggle, dividers, action buttons).

type EvoFilter = 'off' | 'all' | 'missing'

const BTN = 'px-2 py-1 rounded text-xs font-semibold border transition-colors'
const OFF = 'bg-slate-700 border-slate-600 text-slate-300 hover:bg-slate-600'

export function MonFilterControls({
  search,
  onSearch,
  placeholder,
  filterShiny,
  onToggleShiny,
  filterEvo,
  onSetFilterEvo,
  onClear,
  isFiltering,
}: {
  search: string
  onSearch: (v: string) => void
  placeholder: string
  filterShiny: boolean
  onToggleShiny: () => void
  filterEvo: EvoFilter
  onSetFilterEvo: (v: EvoFilter) => void
  onClear?: () => void
  isFiltering?: boolean
}) {
  return (
    <>
      <input
        type="text"
        placeholder={placeholder}
        value={search}
        onChange={e => onSearch(e.target.value)}
        className="bg-slate-800 border border-slate-600 rounded px-2 py-1 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-blue-500 flex-1 min-w-[160px]"
      />
      <button
        className={`${BTN} ${filterShiny ? 'bg-yellow-500 border-yellow-400 text-slate-900' : OFF}`}
        onClick={onToggleShiny}
        title="Show only shiny Pokémon"
      >
        ★ Shiny
      </button>
      <button
        className={`${BTN} ${filterEvo === 'all' ? 'bg-purple-700 border-purple-500 text-white' : OFF}`}
        onClick={() => onSetFilterEvo(filterEvo === 'all' ? 'off' : 'all')}
        title="Show all Pokémon that can evolve"
      >
        Can Evolve
      </button>
      <button
        className={`${BTN} ${filterEvo === 'missing' ? 'bg-orange-600 border-orange-400 text-white' : OFF}`}
        onClick={() => onSetFilterEvo(filterEvo === 'missing' ? 'off' : 'missing')}
        title="Show only Pokémon whose evolution you haven't caught yet"
      >
        Missing Evo
      </button>
      {onClear && isFiltering && (
        <button className={`${BTN} ${OFF}`} onClick={onClear} title="Clear filters">
          Clear Filters
        </button>
      )}
    </>
  )
}
