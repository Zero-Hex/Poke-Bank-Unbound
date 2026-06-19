import { useState, useEffect, useMemo, useRef } from 'react'
import type { SaveData, Pokemon, ViewMode, VaultBox, BankFocus } from '../types/pokemon'
import { movePokemon, sortPC, releasePokemon, speciesTypes, evoTable, exportExcel, exportEvolutions, moveToBox, vaultBatchDeposit, loadVault, dexFlags, speciesToNational, undo, getPreferences, setPreferences, baseStats, listItems, setHeldItem, renameBox, type BagItem } from '../api/client'
import { useViewMode } from '../hooks/useViewMode'
import { PartySidebar } from '../components/PartySidebar'
import { BoxPanel } from '../components/BoxPanel'
import { DetailPanel } from '../components/DetailPanel'
import { SortModal } from '../components/SortModal'
import { ListView } from '../components/ListView'
import { ViewToggle } from '../components/ViewToggle'
import { CompactBoxView } from '../components/CompactBoxView'
import { matchesMissingEvo, matchesSearch } from '../lib/monFilters'
import { toastError, toastWarning, toastSuccess } from '../lib/toast'
import { confirmDialog } from '../lib/confirm'
import { MoveToBoxModal } from '../components/MoveToBoxModal'
import { MonFilterControls } from '../components/MonFilterControls'
import { SelectionBar } from '../components/SelectionBar'
import { TeamsMenu } from '../components/TeamsMenu'

interface Props {
  save: SaveData
  onSaveUpdate: (s: SaveData) => void
  hasPortaPc: boolean
  focus?: BankFocus | null
}

interface DragState { box: number | string; slotNum: number; mon: Pokemon }

const TABS = [
  { label: '1–10',  filter: (b: { box: number }) => b.box >= 1 && b.box <= 10 },
  { label: '11–20', filter: (b: { box: number }) => b.box >= 11 && b.box <= 20 },
  { label: '21–24', filter: (b: { box: number }) => b.box >= 21 && b.box <= 24 },
]

const STAT_ORDER = ['hp','atk','def','spa','spd','spe'] as const
const STAT_LABELS: Record<string,string> = { hp:'HP', atk:'Atk', def:'Def', spa:'SpA', spd:'SpD', spe:'Spe' }

// Format per https://pokepast.es/syntax.html
function makePaste(mons: Pokemon[]): string {
  return mons.map(m => {
    const hasNick = m.nick && m.nick !== m.name
    const header = hasNick
      ? `${m.nick} (${m.name})${m.item ? ` @ ${m.item}` : ''}`
      : `${m.name}${m.item ? ` @ ${m.item}` : ''}`
    const gender = m.gender === 'M' ? '\nGender: Male' : m.gender === 'F' ? '\nGender: Female' : ''
    const ability = `\nAbility: ${m.ability}`
    const level = m.level !== 100 ? `\nLevel: ${m.level}` : ''
    const shiny = m.shiny ? '\nShiny: Yes' : ''
    const ivLines = STAT_ORDER.filter(s => m.ivs[s] < 31).map(s => `${m.ivs[s]} ${STAT_LABELS[s]}`)
    const evLines = m.evs ? STAT_ORDER.filter(s => (m.evs![s] ?? 0) > 0).map(s => `${m.evs![s]} ${STAT_LABELS[s]}`) : []
    const ivStr = ivLines.length ? `\nIVs: ${ivLines.join(' / ')}` : ''
    const evStr = evLines.length ? `\nEVs: ${evLines.join(' / ')}` : ''
    const nature = `\n${m.nature} Nature`
    const moves = m.moves.filter(Boolean).map(mv => `- ${mv}`).join('\n')
    return `${header}${gender}${ability}${level}${shiny}${ivStr}${evStr}${nature}\n${moves}`
  }).join('\n\n')
}

// Inject shiny CSS once
let shinyInjected = false
function injectShinyCSS() {
  if (shinyInjected) return
  shinyInjected = true
  const style = document.createElement('style')
  style.textContent = `
    @keyframes shinyShimmer{0%,100%{background-position:0% 50%}50%{background-position:100% 50%}}
    .shiny-slot{background:linear-gradient(135deg,#1a1a2e,#16213e,#0f3460,#533483,#1a1a2e)!important;background-size:300% 300%!important;animation:shinyShimmer 3s ease infinite!important;border-color:#ffd700!important;border-width:2px!important;box-shadow:0 0 6px 1px rgba(255,215,0,0.5)!important;}
    .shiny-list-row{background:linear-gradient(90deg,rgba(255,215,0,0.08),transparent);}
  `
  document.head.appendChild(style)
}

export function BankView({ save, onSaveUpdate, hasPortaPc, focus }: Props) {
  injectShinyCSS()

  const [activeTab, setActiveTab] = useState(0)
  const [activeBox, setActiveBox] = useState(0)
  const [selectedMon, setSelectedMon] = useState<Pokemon | null>(null)
  const [viewMode, setViewMode] = useViewMode('ub_viewMode', 'grid')
  const [loading, setLoading] = useState(false)
  const [dragState, setDragState] = useState<DragState | null>(null)
  const [showSort, setShowSort] = useState(false)
  const [multiSelected, setMultiSelected] = useState<Set<number>>(new Set())
  // selectMode: 'off' | 'select' (move/vault) | 'release'
  const [selectMode, setSelectMode] = useState<'off' | 'select' | 'release'>('off')
  const [searchQuery, setSearchQuery] = useState('')
  const [filterShiny, setFilterShiny] = useState(false)
  const [filterEvo, setFilterEvo] = useState<'off' | 'all' | 'missing'>('off')
  const [specTypes, setSpecTypes] = useState<Record<string, string[]>>({})
  const [evoSet, setEvoSet] = useState<Set<number>>(new Set())
  const [evoFull, setEvoFull] = useState<Record<string, { target_id: number }[]>>({})
  const [dexCaught, setDexCaught] = useState<Set<number>>(new Set())
  const [speciesNational, setSpeciesNational] = useState<Record<string, number>>({})
  const [vault, setVault] = useState<VaultBox[]>([])
  const [pasteText, setPasteText] = useState<string | null>(null)
  const [showMoveOff, setShowMoveOff] = useState(false)
  const [showPresetBox, setShowPresetBox] = useState(false)
  const [shinyToggle, setShinyToggle] = useState(false)
  const [showAllEvos, setShowAllEvos] = useState(false)
  const [confirmMove, setConfirmMove] = useState(false)
  const [confirmRelease, setConfirmRelease] = useState(true)
  const [baseStatsData, setBaseStatsData] = useState<Record<number, Record<string, number>>>({})
  const [bag, setBag] = useState<BagItem[]>([])
  const [renamingBox, setRenamingBox] = useState<number | null>(null)
  const [renameValue, setRenameValue] = useState('')

  async function handleRenameBox(box: number) {
    setRenamingBox(null)
    try {
      onSaveUpdate(await renameBox(box, renameValue.trim()))
    } catch (err) {
      toastError('Rename failed: ' + (err as Error).message)
    }
  }

  function enterMode(mode: 'select' | 'release') {
    setSelectMode(mode)
    setMultiSelected(new Set())
  }
  function clearMode() {
    setSelectMode('off')
    setMultiSelected(new Set())
  }

  async function handleViewModeChange(m: ViewMode) {
    setViewMode(m)
    if (m !== 'compact') {
      setPreferences({ list_view: m === 'list' }).catch(() => {})
    }
  }

  useEffect(() => {
    speciesTypes().then(setSpecTypes).catch(() => {})
    evoTable().then(tbl => {
      setEvoSet(new Set(Object.keys(tbl).map(Number)))
      setEvoFull(tbl as unknown as Record<string, { target_id: number }[]>)
    }).catch(() => {})
    dexFlags().then(f => setDexCaught(new Set(f.caught))).catch(() => {})
    speciesToNational().then(setSpeciesNational).catch(() => {})
    loadVault().then(setVault).catch(() => {})
    getPreferences().then(p => {
      setShowPresetBox(p.show_preset_box)
      setViewMode(p.list_view ? 'list' : 'grid')
      setShinyToggle(p.shiny_toggle)
      setConfirmMove(p.confirm_move)
      setConfirmRelease(p.confirm_release)
      setShowAllEvos(p.show_all_evos)
    }).catch(() => {})
    baseStats().then(setBaseStatsData).catch(() => {})
  }, [])

  // Keep the bag in sync with the save: team loads and held-item edits both move
  // items, so refetch whenever the save changes (cheap read-only endpoint).
  useEffect(() => { listItems().then(setBag).catch(() => {}) }, [save])

  // Equip from / remove to the bag on the inspected Pokémon. Both conserve items
  // (the backend never creates or destroys one). Refresh the save, the bag, and
  // the selected mon so the panel reflects the change immediately.
  async function handleSetItem(pid: number, action: 'equip' | 'remove', itemId?: number) {
    const { save: updated, items } = await setHeldItem(pid, action, itemId)
    onSaveUpdate(updated)
    setBag(items)
    const all = [
      ...updated.party.filter(Boolean),
      ...updated.boxes.flatMap(b => b.slots.map(s => s.mon).filter(Boolean)),
    ] as Pokemon[]
    setSelectedMon(all.find(m => m.pid === pid) ?? null)
  }

  const currentSave = useMemo((): SaveData => {
    if (!Object.keys(specTypes).length) return save
    function enrich(mon: Pokemon | null): Pokemon | null {
      if (!mon) return null
      const t = specTypes[String(mon.species)]
      return t ? { ...mon, types: t } : mon
    }
    return {
      ...save,
      party: save.party.map(enrich),
      boxes: save.boxes.map(box => ({
        ...box,
        slots: box.slots.map(slot => ({ ...slot, mon: enrich(slot.mon) })),
      })),
    }
  }, [save, specTypes])

  const effectiveTabs = showPresetBox
    ? [...TABS, { label: 'Preset', filter: (b: { box: number }) => b.box === 26 }]
    : TABS

  const tabBoxes = effectiveTabs[activeTab]
    ? currentSave.boxes.filter(effectiveTabs[activeTab].filter)
    : currentSave.boxes

  const currentBox = tabBoxes[activeBox] ?? tabBoxes[0]

  const allPcBoxes = useMemo(
    () => currentSave.boxes.filter(b => b.box <= 25 || (showPresetBox && b.box === 26)),
    [currentSave.boxes, showPresetBox]
  )

  // Unified-search jump: navigate to the focused mon's box and select it. A ref
  // guards on the focus nonce so this fires once per jump, not on every re-render.
  const lastFocus = useRef(0)
  useEffect(() => {
    if (!focus || focus.nonce === lastFocus.current) return
    lastFocus.current = focus.nonce
    if (focus.area === 'party') {
      const m = currentSave.party.find(x => x && x.pid === focus.pid)
      if (m) setSelectedMon(m)
      return
    }
    const tabIdx = effectiveTabs.findIndex(tab => focus.box != null && tab.filter({ box: focus.box }))
    if (tabIdx < 0) return
    const boxesInTab = currentSave.boxes.filter(effectiveTabs[tabIdx].filter)
    const bIdx = boxesInTab.findIndex(b => b.box === focus.box)
    setActiveTab(tabIdx)
    setActiveBox(bIdx >= 0 ? bIdx : 0)
    const m = boxesInTab[bIdx]?.slots[focus.slot - 1]?.mon
    if (m) setSelectedMon(m)
  }, [focus, currentSave, effectiveTabs])

  async function handleDrop(target: { box: number | string; slotNum: number }) {
    if (!dragState) return
    if (dragState.box === target.box && dragState.slotNum === target.slotNum) return
    // Gate party ↔ PC moves behind Porta-PC item ownership
    const isPartyMove = dragState.box === 'party' || target.box === 'party'
    if (isPartyMove && !hasPortaPc) {
      toastWarning('You need the Porta-PC item to move Pokémon between your Party and PC. Earn it in-game first!')
      return
    }
    if (confirmMove && !(await confirmDialog('Are you sure you want to perform this action?', { confirmLabel: 'Yes' }))) {
      setDragState(null)
      return
    }
    setLoading(true)
    try {
      const updated = await movePokemon([{
        from: { box: dragState.box, slot: dragState.slotNum },
        to: { box: target.box, slot: target.slotNum },
      }])
      onSaveUpdate(updated)
      if (selectedMon) {
        const all = [
          ...updated.party.filter(Boolean),
          ...updated.boxes.flatMap(b => b.slots.map(s => s.mon).filter(Boolean)),
        ] as Pokemon[]
        setSelectedMon(all.find(m => m.pid === selectedMon.pid) ?? null)
      }
    } catch (err) {
      toastError('Move failed: ' + (err as Error).message)
    } finally {
      setLoading(false)
      setDragState(null)
    }
  }

  async function handleSort(sortMode: string, scope: string, reserveBoxes: number) {
    setLoading(true)
    try {
      const updated = await sortPC(sortMode, scope, currentBox?.box ?? 1, reserveBoxes)
      onSaveUpdate(updated)
    } catch (err) {
      toastError('Sort failed: ' + (err as Error).message)
    } finally {
      setLoading(false)
    }
  }

  async function handleRelease() {
    if (multiSelected.size === 0) return
    const allMons = [
      ...currentSave.party.filter(Boolean),
      ...currentSave.boxes.flatMap(b => b.slots.map(s => s.mon).filter(Boolean)),
    ] as Pokemon[]
    const names = Array.from(multiSelected).map(pid => allMons.find(m => m.pid === pid)?.name ?? '?').join(', ')
    if (confirmRelease && !(await confirmDialog(`Release ${multiSelected.size} Pokémon? (${names})\nThis cannot be undone.`, { title: 'Release Pokémon', confirmLabel: 'Release', danger: true }))) return

    const items: { box: number | string; slot: number }[] = []
    for (const box of currentSave.boxes) {
      for (let i = 0; i < box.slots.length; i++) {
        const mon = box.slots[i].mon
        if (mon && multiSelected.has(mon.pid)) items.push({ box: box.box, slot: i + 1 })
      }
    }
    for (let i = 0; i < currentSave.party.length; i++) {
      const mon = currentSave.party[i]
      if (mon && multiSelected.has(mon.pid)) items.push({ box: 'party', slot: i + 1 })
    }

    setLoading(true)
    try {
      const updated = await releasePokemon(items)
      onSaveUpdate(updated)
      clearMode()
    } catch (err) {
      toastError('Release failed: ' + (err as Error).message)
    } finally {
      setLoading(false)
    }
  }

  async function handleSendToVault() {
    if (multiSelected.size === 0) return
    const items: { box: number | string; slot: number }[] = []
    for (const box of currentSave.boxes) {
      for (let i = 0; i < box.slots.length; i++) {
        const mon = box.slots[i].mon
        if (mon && multiSelected.has(mon.pid)) items.push({ box: box.box, slot: i + 1 })
      }
    }
    if (items.length === 0) return
    if (confirmMove && !(await confirmDialog(`Are you sure you want to perform this action?`, { confirmLabel: 'Yes' }))) return
    setLoading(true)
    try {
      const vaultBoxes = await loadVault()
      const emptySlots: { box: number; slot: number }[] = []
      for (const vb of vaultBoxes) {
        for (let i = 0; i < vb.slots.length; i++) {
          if (!vb.slots[i].mon) emptySlots.push({ box: vb.box, slot: i + 1 })
        }
      }
      if (emptySlots.length < items.length) {
        toastWarning(`Not enough vault space (need ${items.length}, have ${emptySlots.length} empty slots)`)
        return
      }
      const depositItems = items.map((item, i) => ({
        from_box: item.box,
        from_slot: item.slot,
        to_vault_box: emptySlots[i].box,
        to_vault_slot: emptySlots[i].slot,
      }))
      const res = await vaultBatchDeposit(depositItems)
      onSaveUpdate(res.save)
      clearMode()
    } catch (err) {
      toastError('Vault deposit failed: ' + (err as Error).message)
    } finally {
      setLoading(false)
    }
  }

  async function handleMoveOff(targetBox: number) {
    setShowMoveOff(false)
    if (multiSelected.size === 0) return
    const items: { box: number | string; slot: number }[] = []
    for (const box of currentSave.boxes) {
      for (let i = 0; i < box.slots.length; i++) {
        const mon = box.slots[i].mon
        if (mon && multiSelected.has(mon.pid)) items.push({ box: box.box, slot: i + 1 })
      }
    }
    if (items.length === 0) return
    if (confirmMove && !(await confirmDialog('Are you sure you want to perform this action?', { confirmLabel: 'Yes' }))) return
    setLoading(true)
    try {
      const updated = await moveToBox(items, targetBox)
      onSaveUpdate(updated)
      clearMode()
    } catch (err) {
      toastError('Move failed: ' + (err as Error).message)
    } finally {
      setLoading(false)
    }
  }

  function handlePokePaste() {
    // Default: party mons. If multi-selected, use those instead.
    const party = currentSave.party.filter(Boolean) as Pokemon[]
    if (multiSelected.size > 0) {
      const allMons = [
        ...party,
        ...currentSave.boxes.flatMap(b => b.slots.map(s => s.mon).filter(Boolean)),
      ] as Pokemon[]
      const sel = allMons.filter(m => multiSelected.has(m.pid))
      if (sel.length > 0) { setPasteText(makePaste(sel)); return }
    }
    if (party.length === 0) { toastWarning('Party is empty'); return }
    setPasteText(makePaste(party))
  }

  async function handleExportExcel() {
    setLoading(true)
    try { await exportExcel() }
    catch (err) { toastError('Export failed: ' + (err as Error).message) }
    finally { setLoading(false) }
  }

  async function handleEvoReport() {
    setLoading(true)
    try { await exportEvolutions() }
    catch (err) { toastError('Evo report failed: ' + (err as Error).message) }
    finally { setLoading(false) }
  }

  async function handleUndo() {
    setLoading(true)
    try {
      const newSave = await undo()
      onSaveUpdate(newSave)
      setSelectedMon(null)
      setMultiSelected(new Set())
      clearMode()
    }
    catch (err) { toastError('Undo failed: ' + (err as Error).message) }
    finally { setLoading(false) }
  }

  function toggleMultiSelect(mon: Pokemon) {
    setMultiSelected(prev => {
      const next = new Set(prev)
      if (next.has(mon.pid)) next.delete(mon.pid)
      else next.add(mon.pid)
      return next
    })
  }

  function handleSelect(mon: Pokemon) {
    if (selectMode !== 'off') toggleMultiSelect(mon)
    else setSelectedMon(mon)
  }

  const searchLower = searchQuery.toLowerCase().trim()

  // Species you own more than one of across PC + vault (e.g. two Pidgeys), so
  // the "duplicate" search keyword surfaces extras to trade/release.
  const duplicateSpecies = useMemo(() => {
    const counts = new Map<number, number>()
    for (const box of currentSave.boxes) {
      for (const s of box.slots) {
        if (s.mon) counts.set(s.mon.species, (counts.get(s.mon.species) ?? 0) + 1)
      }
    }
    for (const vbox of vault) {
      for (const s of vbox.slots) {
        if (s.mon) counts.set(s.mon.species, (counts.get(s.mon.species) ?? 0) + 1)
      }
    }
    return new Set([...counts.entries()].filter(([, n]) => n > 1).map(([sp]) => sp))
  }, [currentSave.boxes, vault])

  // Species to mark with the evo badge/background. Default: only those whose
  // evolution you haven't caught yet; with "Show all evolutions" on, every
  // evolvable species. (Search/filter still use the full evoSet below.)
  const evoFlagSet = useMemo(() => (
    showAllEvos
      ? evoSet
      : new Set([...evoSet].filter(s => matchesMissingEvo(s, evoSet, evoFull, speciesNational, dexCaught)))
  ), [showAllEvos, evoSet, evoFull, speciesNational, dexCaught])

  function monMatchesSearch(m: Pokemon): boolean {
    return matchesSearch(m, searchLower, evoSet, duplicateSpecies)
  }

  function monMatchesFilters(m: Pokemon): boolean {
    if (filterShiny && !m.shiny) return false
    if (filterEvo === 'all' && !evoSet.has(m.species)) return false
    if (filterEvo === 'missing' && !matchesMissingEvo(m.species, evoSet, evoFull, speciesNational, dexCaught)) return false
    return true
  }

  const isFiltering = searchLower || filterShiny || filterEvo !== 'off'
  const searchResults = isFiltering
    ? [
        ...currentSave.boxes.flatMap(box =>
          box.slots
            .filter(s => s.mon)
            .filter(s => monMatchesSearch(s.mon!) && monMatchesFilters(s.mon!))
            .map(s => s.mon!)
        ),
        ...vault.flatMap(vbox =>
          vbox.slots
            .filter(s => s.mon)
            .filter(s => monMatchesSearch(s.mon!) && monMatchesFilters(s.mon!))
            .map(s => ({ ...s.mon!, box: `vault:${vbox.box}` as any, slot: vbox.slots.indexOf(s) + 1 }))
        )
      ]
    : null

  return (
    <div className="flex flex-1 min-h-0 overflow-hidden">
      <PartySidebar
        party={currentSave.party}
        selectedPid={selectedMon?.pid}
        onSelect={handleSelect}
        onDragStart={setDragState}
        onDrop={handleDrop}
        hasPortaPc={hasPortaPc}
        shinyToggle={shinyToggle}
      />

      <div className="flex flex-col flex-1 min-h-0 overflow-hidden">
        {/* Floating action banner — shown when in select or release mode */}
        {selectMode !== 'off' && (
          <SelectionBar
            onCancel={clearMode}
            instruction={selectMode === 'select'
              ? (multiSelected.size === 0
                  ? 'Click Pokémon to select — Send to Vault or Move to Box'
                  : `${multiSelected.size} selected — click more, Send to Vault, or Move to Box`)
              : (multiSelected.size === 0
                  ? 'Click Pokémon to select for release'
                  : `${multiSelected.size} selected for release — click more or confirm`)}
          >
            {selectMode === 'select' ? (
              <>
                <button
                  className="px-3 py-1 rounded text-xs font-semibold bg-purple-700 border border-purple-500 text-white hover:bg-purple-600 transition-colors"
                  onClick={handleSendToVault}
                  disabled={multiSelected.size === 0}
                >
                  Send {multiSelected.size > 0 ? multiSelected.size : ''} to Vault
                </button>
                <button
                  className="px-3 py-1 rounded text-xs font-semibold bg-slate-700 border border-slate-500 text-white hover:bg-slate-600 transition-colors"
                  onClick={() => setShowMoveOff(true)}
                  disabled={multiSelected.size === 0}
                >
                  Move to Box
                </button>
              </>
            ) : (
              <button
                className="px-3 py-1 rounded text-xs font-semibold bg-red-700 border border-red-600 text-white hover:bg-red-600 transition-colors"
                onClick={handleRelease}
                disabled={multiSelected.size === 0}
              >
                Release {multiSelected.size > 0 ? `${multiSelected.size} Pokémon` : ''}
              </button>
            )}
          </SelectionBar>
        )}

        {/* Toolbar */}
        <div className="flex items-center gap-1.5 px-3 py-1.5 border-b border-slate-700 bg-slate-900 flex-none flex-wrap">
          <ViewToggle mode={viewMode as ViewMode} onChange={handleViewModeChange} />
          <div className="w-px h-4 bg-slate-600 mx-0.5" />
          <MonFilterControls
            search={searchQuery}
            onSearch={setSearchQuery}
            placeholder="Search by name, nature, ability, item, move, type, shiny, duplicate…"
            filterShiny={filterShiny}
            onToggleShiny={() => setFilterShiny(s => !s)}
            filterEvo={filterEvo}
            onSetFilterEvo={setFilterEvo}
          />
          <div className="w-px h-4 bg-slate-600 mx-0.5" />
          <div className="flex-1" />
          <TeamsMenu party={currentSave.party} onLoaded={onSaveUpdate} />
          <button
            className={`px-2 py-1 rounded text-xs font-semibold border transition-colors ${selectMode === 'select' ? 'bg-blue-700 border-blue-500 text-white' : 'bg-slate-700 border-slate-600 text-slate-300 hover:bg-slate-600'}`}
            onClick={() => selectMode === 'select' ? clearMode() : enterMode('select')}
            title="Select Pokémon to move or send to Vault"
          >
            Multi-Move
          </button>
          <button
            className={`px-2 py-1 rounded text-xs font-semibold border transition-colors ${selectMode === 'release' ? 'bg-red-800 border-red-600 text-white' : 'bg-slate-700 border-slate-600 text-slate-300 hover:bg-slate-600'}`}
            onClick={() => selectMode === 'release' ? clearMode() : enterMode('release')}
            title="Select Pokémon to release"
          >
            Release
          </button>
          {selectMode !== 'off' && (
            <>
              <button
                className="px-2 py-1 rounded text-xs font-semibold bg-slate-700 border border-slate-600 text-slate-300 hover:bg-slate-600 transition-colors"
                onClick={() => {
                  const boxPids = currentBox?.slots
                    .map(s => s.mon)
                    .filter(Boolean)
                    .map(m => m!.pid) ?? []
                  setMultiSelected(prev => {
                    const next = new Set(prev)
                    boxPids.forEach(pid => next.add(pid))
                    return next
                  })
                }}
                title="Select all Pokémon in current box"
              >
                Select All
              </button>
              <button
                className="px-2 py-1 rounded text-xs font-semibold bg-slate-700 border border-slate-600 text-slate-300 hover:bg-slate-600 transition-colors"
                onClick={() => setMultiSelected(new Set())}
                title="Deselect all Pokémon"
              >
                Deselect All
              </button>
            </>
          )}
          <div className="w-px h-4 bg-slate-600 mx-0.5" />
          <button
            className="px-2 py-1 rounded text-xs font-semibold bg-slate-700 border border-slate-600 text-slate-300 hover:bg-slate-600 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
            onClick={handleUndo}
            disabled={loading}
            title="Undo last action"
          >
            Undo
          </button>
          <button
            className="px-2 py-1 rounded text-xs font-semibold bg-slate-700 border border-slate-600 text-slate-300 hover:bg-slate-600 transition-colors"
            onClick={() => setShowSort(true)}
          >
            Sort
          </button>
          <button
            className="px-2 py-1 rounded text-xs font-semibold bg-slate-700 border border-slate-600 text-slate-300 hover:bg-slate-600 transition-colors"
            onClick={handlePokePaste}
            title="PokéPaste — defaults to party, or use selected Pokémon"
          >
            PokéPaste
          </button>
          <button
            className="px-2 py-1 rounded text-xs font-semibold bg-slate-700 border border-slate-600 text-slate-300 hover:bg-slate-600 transition-colors"
            onClick={handleExportExcel}
            title="Export all Pokémon to Excel"
          >
            Export Excel
          </button>
          <button
            className="px-2 py-1 rounded text-xs font-semibold bg-slate-700 border border-slate-600 text-slate-300 hover:bg-slate-600 transition-colors"
            onClick={handleEvoReport}
            title="Export evolution report"
          >
            Evo Report
          </button>
        </div>

        {isFiltering ? (
          <div className="flex-1 overflow-auto p-2">
            <div className="text-xs text-slate-400 mb-2 px-1 flex items-center gap-2">
              <span>{searchResults?.length ?? 0} results</span>
              {searchLower && <span className="text-slate-500">for "{searchQuery}"</span>}
              {filterShiny && <span className="text-yellow-400">★ Shiny</span>}
              {filterEvo === 'all' && <span className="text-purple-400">Can Evolve</span>}
              {filterEvo === 'missing' && <span className="text-orange-400">Missing Evo</span>}
            </div>
            {searchResults?.map((mon, i) => {
              const isSelected = selectedMon?.pid === mon.pid
              const isMulti = multiSelected.has(mon.pid)
              return (
                <div
                  key={i}
                  className={`flex items-center gap-2 px-2 py-1 rounded border mb-0.5 cursor-pointer text-xs
                    ${isSelected ? 'bg-blue-900 border-blue-500' : isMulti ? 'bg-purple-900 border-purple-500' : 'bg-slate-800 border-slate-700 hover:bg-slate-700'}
                  `}
                  onClick={() => handleSelect(mon)}
                >
                  <span className="text-slate-500">
                    {typeof mon.box === 'string' && mon.box.startsWith('vault:')
                      ? `Vault ${mon.box.replace('vault:', '')} #${mon.slot}`
                      : `Box ${mon.box} #${mon.slot}`}
                  </span>
                  {mon.shiny && <span className="text-yellow-400">★</span>}
                  {evoFlagSet.has(mon.species) && <span className="text-purple-400 text-[9px]">evo</span>}
                  <span className="text-white font-medium">{mon.nick || mon.name}</span>
                  <span className="text-slate-400">Lv.{mon.level}</span>
                  {mon.types?.map(t => (
                    <span key={t} className="px-1 py-0.5 rounded text-[9px] font-bold text-white bg-slate-600">{t}</span>
                  ))}
                </div>
              )
            })}
          </div>
        ) : viewMode === 'compact' ? (
          <CompactBoxView
            boxes={allPcBoxes}
            selectedPid={selectedMon?.pid}
            onSelect={handleSelect}
            onDragStart={setDragState}
            onDrop={handleDrop}
            multiSelected={selectMode !== 'off' ? multiSelected : undefined}
            selectColor={selectMode === 'release' ? 'release' : 'move'}
            evoSet={evoFlagSet}
            shinyToggle={shinyToggle}
          />
        ) : (
          <>
            {viewMode !== 'list' && (
              <>
                <div className="flex gap-0 border-b border-slate-700 bg-slate-900 flex-none overflow-x-auto">
                  {effectiveTabs.map((tab, idx) => (
                    <button
                      key={idx}
                      className={`px-3 py-1.5 text-xs font-medium transition-colors whitespace-nowrap border-r border-slate-700
                        ${activeTab === idx ? 'bg-slate-700 text-white' : 'text-slate-400 hover:text-white hover:bg-slate-800'}
                      `}
                      onClick={() => { setActiveTab(idx); setActiveBox(0) }}
                    >
                      {tab.label}
                    </button>
                  ))}
                </div>

                <div className="flex flex-wrap gap-0.5 px-2 py-1 border-b border-slate-700 bg-slate-900/50 flex-none overflow-x-auto" title="Double-click a box to rename it">
                  {tabBoxes.map((box, idx) => (
                    renamingBox === box.box ? (
                      <input
                        key={idx}
                        autoFocus
                        className="px-1 py-0.5 text-[10px] rounded bg-slate-950 border border-blue-500 text-white w-20 focus:outline-none"
                        maxLength={8}
                        value={renameValue}
                        onChange={e => setRenameValue(e.target.value)}
                        onKeyDown={e => {
                          if (e.key === 'Enter') handleRenameBox(box.box)
                          if (e.key === 'Escape') setRenamingBox(null)
                        }}
                        onBlur={() => handleRenameBox(box.box)}
                      />
                    ) : (
                      <button
                        key={idx}
                        className={`px-2 py-0.5 text-[10px] rounded transition-colors whitespace-nowrap
                          ${activeBox === idx ? 'bg-blue-700 text-white' : 'text-slate-400 hover:text-white hover:bg-slate-700'}
                        `}
                        onClick={() => setActiveBox(idx)}
                        onDoubleClick={() => {
                          if (box.box >= 1 && box.box <= 24) {
                            setRenameValue(box.name?.startsWith('Box ') ? '' : (box.name || ''))
                            setRenamingBox(box.box)
                          }
                        }}
                        title={box.box <= 24 ? 'Double-click to rename' : undefined}
                      >
                        {box.name || `Box ${box.box}`}
                      </button>
                    )
                  ))}
                </div>
              </>
            )}

            {currentBox && (
              viewMode === 'list' ? (
                <ListView
                  boxes={allPcBoxes}
                  selectedPid={selectedMon?.pid}
                  onSelect={handleSelect}
                  multiSelected={selectMode !== 'off' ? multiSelected : undefined}
                  selectColor={selectMode === 'release' ? 'release' : 'move'}
                />
              ) : (
                <BoxPanel
                  box={currentBox}
                  viewMode={viewMode as ViewMode}
                  selectedPid={selectedMon?.pid}
                  onSelect={handleSelect}
                  onDragStart={setDragState}
                  onDrop={handleDrop}
                  multiSelected={selectMode !== 'off' ? multiSelected : undefined}
                  selectColor={selectMode === 'release' ? 'release' : 'move'}
                  evoSet={evoFlagSet}
                  shinyToggle={shinyToggle}
                />
              )
            )}
          </>
        )}
      </div>

      <DetailPanel mon={selectedMon} evoFull={evoFull} baseStatsData={baseStatsData} bag={bag} onSetItem={handleSetItem} />

      {showSort && (
        <SortModal onClose={() => setShowSort(false)} onSort={handleSort} />
      )}

      {/* PokéPaste modal */}
      {pasteText !== null && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60" onClick={() => setPasteText(null)}>
          <div className="bg-slate-800 rounded-lg p-4 w-[600px] max-w-[95vw] max-h-[80vh] flex flex-col" onClick={e => e.stopPropagation()}>
            <div className="flex items-center justify-between mb-2">
              <span className="text-white font-semibold text-sm">PokéPaste</span>
              <div className="flex gap-2">
                <button
                  className="px-3 py-1 text-xs bg-blue-700 hover:bg-blue-600 text-white rounded"
                  onClick={() => navigator.clipboard.writeText(pasteText).then(() => toastSuccess('Copied!'))}
                >
                  Copy
                </button>
                <button className="px-3 py-1 text-xs bg-slate-600 hover:bg-slate-500 text-white rounded" onClick={() => setPasteText(null)}>
                  Close
                </button>
              </div>
            </div>
            <textarea
              className="flex-1 bg-slate-900 text-slate-200 text-xs font-mono p-2 rounded resize-none outline-none overflow-auto"
              value={pasteText}
              readOnly
              rows={20}
            />
          </div>
        </div>
      )}

      {/* Move to Box modal */}
      {showMoveOff && (
        <MoveToBoxModal
          title={`Move ${multiSelected.size} Pokémon to box:`}
          targets={currentSave.boxes.map(box => {
            const free = box.slots.filter(s => !s.mon).length
            return { box: box.box as number, label: box.name || `Box ${box.box}`, free, enough: free >= multiSelected.size }
          })}
          onPick={b => handleMoveOff(b)}
          onCancel={() => setShowMoveOff(false)}
        />
      )}

      {loading && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40">
          <div className="bg-slate-800 px-6 py-3 rounded-lg text-white text-sm font-semibold">LOADING...</div>
        </div>
      )}
    </div>
  )
}
