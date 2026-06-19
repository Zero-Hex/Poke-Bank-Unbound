// BuilderView — Showdown-style team planning against what you actually own.
//
// Two ways in: paste a standard Showdown team, or use the guided EDITOR — pick
// any species and the editor only OFFERS legal choices (its real abilities, its
// actual legal move pool, natures, items), then generates the same paste.
// Either way the report shows:
//   1. STRICT legality per set (illegal builds are called out with reasons)
//   2. The ownership checklist: own it / evolve up to it / need to obtain it,
//      which build moves your best-matching mon already knows vs. still needs
//      teaching, whether its nature + ability line up, item in bag or not
//   3. Team type coverage: super-effective holes + shared weaknesses
// Designs can be saved by name (stored as pokepaste text, global across saves).
//
// Entirely read-only: the builder never writes a save (Rule 1 by construction).

import { useEffect, useState } from 'react'
import {
  builderChecklist, builderExportParty, builderCatalog, builderSpeciesOptions,
  builderBuilds, builderSaveBuild, builderDeleteBuild, baseStats,
  type BuilderReport, type BuilderChecklistMember, type BuilderMemberValidation,
  type BuilderCatalog, type BuilderSpeciesOptions,
} from '../api/client'
import { toast } from '../lib/toast'
import { confirmDialog } from '../lib/confirm'

const SAMPLE = `Garchomp @ Choice Scarf
Ability: Rough Skin
EVs: 252 Atk / 4 Def / 252 Spe
Jolly Nature
- Earthquake
- Dragon Claw
- Swords Dance
- Fire Fang`

const TYPE_COLORS: Record<string, string> = {
  Normal: 'bg-stone-500', Fire: 'bg-orange-600', Water: 'bg-blue-600',
  Electric: 'bg-yellow-500', Grass: 'bg-green-600', Ice: 'bg-cyan-500',
  Fighting: 'bg-red-700', Poison: 'bg-purple-600', Ground: 'bg-amber-700',
  Flying: 'bg-indigo-400', Psychic: 'bg-pink-600', Bug: 'bg-lime-600',
  Rock: 'bg-yellow-700', Ghost: 'bg-violet-700', Dragon: 'bg-indigo-700',
  Dark: 'bg-zinc-700', Steel: 'bg-slate-500', Fairy: 'bg-pink-400',
}

const STATS = ['hp', 'atk', 'def', 'spa', 'spd', 'spe'] as const
type Stat = typeof STATS[number]
const STAT_LABEL: Record<Stat, string> = { hp: 'HP', atk: 'Atk', def: 'Def', spa: 'SpA', spd: 'SpD', spe: 'Spe' }

// Nature i (canonical pid%25 order) raises NATURE_ORDER[i/5] and lowers
// NATURE_ORDER[i%5]; equal indices = neutral. Matches the game exactly.
const NATURE_ORDER: Stat[] = ['atk', 'def', 'spe', 'spa', 'spd']
function natureEffect(natures: string[], nature: string): { up: Stat | null; down: Stat | null } {
  const i = natures.indexOf(nature)
  if (i < 0 || Math.floor(i / 5) === i % 5) return { up: null, down: null }
  return { up: NATURE_ORDER[Math.floor(i / 5)], down: NATURE_ORDER[i % 5] }
}

// Gen III stat formula. IVs/EVs are the only INPUTS — the real stat is pure
// derivation from base + level + nature. Anchors: Jolly 252 Spe 31 IV Lv100
// Garchomp = 333 Spe; Shedinja (base HP 1) is always 1 HP.
function calcStat(stat: Stat, base: number, iv: number, ev: number, level: number,
                  eff: { up: Stat | null; down: Stat | null }): number {
  const core = Math.floor(((2 * base + iv + Math.floor(ev / 4)) * level) / 100)
  if (stat === 'hp') return base === 1 ? 1 : core + level + 10
  let v = core + 5
  if (eff.up === stat) v = Math.floor(v * 1.1)
  else if (eff.down === stat) v = Math.floor(v * 0.9)
  return v
}

function TypeChip({ t }: { t: string }) {
  return (
    <span className={`inline-block px-1.5 py-0.5 rounded text-[10px] font-bold text-white ${TYPE_COLORS[t] ?? 'bg-slate-600'}`}>
      {t}
    </span>
  )
}

// ── Guided editor ─────────────────────────────────────────────────────────────

interface SlotDraft {
  species: string
  level: string
  item: string
  ability: string
  nature: string
  moves: string[]
  evs: Record<Stat, string>
  ivs: Record<Stat, string>   // blank = 31 (a perfect IV, Showdown's default)
  opts: BuilderSpeciesOptions | null
}

const blankSpread = (): Record<Stat, string> =>
  ({ hp: '', atk: '', def: '', spa: '', spd: '', spe: '' })

const emptySlot = (): SlotDraft => ({
  species: '', level: '100', item: '', ability: '', nature: '',
  moves: ['', '', '', ''], evs: blankSpread(), ivs: blankSpread(),
  opts: null,
})

const ivOf = (s: SlotDraft, st: Stat): number => {
  const v = parseInt(s.ivs[st], 10)
  return Number.isFinite(v) ? Math.max(0, Math.min(31, v)) : 31
}

function slotToSet(s: SlotDraft): string | null {
  if (!s.species.trim()) return null
  let head = s.species.trim()
  if (s.item.trim()) head += ` @ ${s.item.trim()}`
  const lines = [head]
  if (s.ability) lines.push(`Ability: ${s.ability}`)
  const lvl = parseInt(s.level, 10)
  if (lvl && lvl !== 100) lines.push(`Level: ${lvl}`)
  const evs = STATS.filter(st => (parseInt(s.evs[st], 10) || 0) > 0)
    .map(st => `${parseInt(s.evs[st], 10)} ${STAT_LABEL[st]}`)
  if (evs.length) lines.push(`EVs: ${evs.join(' / ')}`)
  if (s.nature) lines.push(`${s.nature} Nature`)
  const ivs = STATS.filter(st => ivOf(s, st) !== 31)
    .map(st => `${ivOf(s, st)} ${STAT_LABEL[st]}`)
  if (ivs.length) lines.push(`IVs: ${ivs.join(' / ')}`)
  for (const m of s.moves) if (m.trim()) lines.push(`- ${m.trim()}`)
  return lines.join('\n')
}

function evTotal(s: SlotDraft): number {
  return STATS.reduce((t, st) => t + (parseInt(s.evs[st], 10) || 0), 0)
}

function SlotEditor({ slot, idx, catalog, stats, onChange, onRemove }: {
  slot: SlotDraft; idx: number; catalog: BuilderCatalog
  stats: Record<number, Record<string, number>> | null
  onChange: (s: SlotDraft) => void; onRemove: () => void
}) {
  const set = (patch: Partial<SlotDraft>) => onChange({ ...slot, ...patch })
  const total = evTotal(slot)
  const base = slot.opts && stats ? stats[slot.opts.species_id] : null
  const eff = natureEffect(catalog.natures, slot.nature)
  const level = Math.max(1, Math.min(100, parseInt(slot.level, 10) || 100))

  const pickSpecies = async (name: string) => {
    set({ species: name })
    if (!catalog.species.some(s => s.name === name)) return
    try {
      const opts = await builderSpeciesOptions(name)
      // Reset choices the new species may not legally have.
      onChange({
        ...slot, species: name, opts,
        ability: opts.abilities.length === 1 ? opts.abilities[0] : '',
        moves: ['', '', '', ''],
      })
    } catch {
      onChange({ ...slot, species: name, opts: null })
    }
  }

  return (
    <div className="rounded-lg bg-slate-900 border border-slate-700 p-2 space-y-1.5">
      <div className="flex items-center gap-1.5">
        <input
          className="flex-1 min-w-0 bg-slate-800 border border-slate-700 rounded px-2 py-1 text-xs"
          placeholder={`Pokémon ${idx + 1}…`}
          list="bv-species"
          value={slot.species}
          onChange={e => pickSpecies(e.target.value)}
        />
        {slot.opts && slot.opts.types.map(t => <TypeChip key={t} t={t} />)}
        <button className="text-slate-500 hover:text-red-400 text-xs px-1" title="Remove" onClick={onRemove}>✕</button>
      </div>
      <div className="flex gap-1.5">
        <select
          className="flex-1 min-w-0 bg-slate-800 border border-slate-700 rounded px-1.5 py-1 text-xs"
          value={slot.ability}
          onChange={e => set({ ability: e.target.value })}
          disabled={!slot.opts}
        >
          <option value="">Ability…</option>
          {slot.opts?.abilities.map(a => <option key={a} value={a}>{a}</option>)}
        </select>
        <select
          className="flex-1 min-w-0 bg-slate-800 border border-slate-700 rounded px-1.5 py-1 text-xs"
          value={slot.nature}
          onChange={e => set({ nature: e.target.value })}
        >
          <option value="">Nature…</option>
          {catalog.natures.map(n => {
            const e2 = natureEffect(catalog.natures, n)
            const tag = e2.up ? ` (+${STAT_LABEL[e2.up]} −${STAT_LABEL[e2.down!]})` : ''
            return <option key={n} value={n}>{n}{tag}</option>
          })}
        </select>
        <input
          className="w-14 bg-slate-800 border border-slate-700 rounded px-1.5 py-1 text-xs"
          type="number" min={1} max={100} title="Level"
          value={slot.level}
          onChange={e => set({ level: e.target.value })}
        />
      </div>
      <input
        className="w-full bg-slate-800 border border-slate-700 rounded px-2 py-1 text-xs"
        placeholder="Held item…"
        list="bv-items"
        value={slot.item}
        onChange={e => set({ item: e.target.value })}
      />
      <div className="grid grid-cols-2 gap-1.5">
        {slot.moves.map((mv, i) => {
          const match = slot.opts?.moves.find(m => m.name.toLowerCase() === mv.trim().toLowerCase())
          return (
            <div key={i}>
              <input
                className="w-full bg-slate-800 border border-slate-700 rounded px-2 py-1 text-xs"
                placeholder={`Move ${i + 1}…`}
                list={`bv-moves-${idx}`}
                value={mv}
                disabled={!slot.opts}
                onChange={e => {
                  const moves = [...slot.moves]; moves[i] = e.target.value
                  set({ moves })
                }}
              />
              {match && (
                <div className="flex items-center gap-1 mt-0.5 pl-1">
                  <TypeChip t={match.type} />
                  <span className="text-[9px] text-slate-500">{match.split}{match.power ? ` · ${match.power}` : ''}</span>
                </div>
              )}
            </div>
          )
        })}
      </div>
      {/* Pure-name options: a datalist filters on the option TEXT, so the name
          must be the visible text or typing a name won't suggest. Move details
          show in the inline hint under each field instead. */}
      <datalist id={`bv-moves-${idx}`}>
        {slot.opts?.moves.map(m => <option key={m.id} value={m.name} />)}
      </datalist>
      {/* EVs + IVs are the only stat INPUTS; the stats row below is derived. */}
      <div className="flex items-center gap-1">
        <span className="text-[9px] text-slate-500 w-5 flex-none" title="Effort Values (0–252 each, 510 total)">EV</span>
        {STATS.map(st => (
          <label key={st} className="flex-1 min-w-0">
            <span className="block text-[9px] text-slate-500 text-center">{STAT_LABEL[st]}</span>
            <input
              className="w-full bg-slate-800 border border-slate-700 rounded px-1 py-0.5 text-[11px] text-center"
              type="number" min={0} max={252} placeholder="0"
              value={slot.evs[st]}
              onChange={e => set({ evs: { ...slot.evs, [st]: e.target.value } })}
            />
          </label>
        ))}
        <span className={`text-[10px] w-12 text-right ${total > 510 ? 'text-red-400 font-bold' : 'text-slate-500'}`}>
          {total}/510
        </span>
      </div>
      <div className="flex items-center gap-1">
        <span className="text-[9px] text-slate-500 w-5 flex-none" title="Individual Values (0–31 each; blank = a perfect 31)">IV</span>
        {STATS.map(st => (
          <input
            key={st}
            className="flex-1 min-w-0 bg-slate-800 border border-slate-700 rounded px-1 py-0.5 text-[11px] text-center"
            type="number" min={0} max={31} placeholder="31" title={STAT_LABEL[st]}
            value={slot.ivs[st]}
            onChange={e => set({ ivs: { ...slot.ivs, [st]: e.target.value } })}
          />
        ))}
        <span className="w-12 flex-none" />
      </div>
      {base && (
        <div className="flex items-center gap-1" title="Computed from base stats + level + nature + IVs + EVs — exactly what the mon will have in-game">
          <span className="text-[9px] text-slate-500 w-5 flex-none">→</span>
          {STATS.map(st => {
            const v = calcStat(st, base[st] ?? 0, ivOf(slot, st),
                               parseInt(slot.evs[st], 10) || 0, level, eff)
            const tone = eff.up === st ? 'text-emerald-300' : eff.down === st ? 'text-red-300' : 'text-slate-200'
            return (
              <span key={st} className={`flex-1 min-w-0 text-center text-[11px] font-semibold ${tone}`}>
                {v}
              </span>
            )
          })}
          <span className="w-12 flex-none" />
        </div>
      )}
    </div>
  )
}

// ── Report rendering ──────────────────────────────────────────────────────────

function MemberCard({ m, v }: { m: BuilderChecklistMember; v: BuilderMemberValidation }) {
  const best = m.best_match
  const ownState = m.owned ? 'owned' : (m.via_preevo?.length ? 'preevo' : 'missing')
  const border = !v.legal ? 'border-red-700' :
    ownState === 'owned' ? 'border-emerald-700' :
    ownState === 'preevo' ? 'border-amber-600' : 'border-slate-700'

  return (
    <div className={`rounded-lg bg-slate-900 border ${border} p-3 space-y-2`}>
      <div className="flex items-center gap-2">
        <span className="font-bold text-sm">{m.nickname ? `${m.nickname} (${m.species})` : m.species}</span>
        {!v.legal ? (
          <span className="text-[10px] font-bold px-1.5 py-0.5 rounded bg-red-900 text-red-200">ILLEGAL</span>
        ) : ownState === 'owned' ? (
          <span className="text-[10px] font-bold px-1.5 py-0.5 rounded bg-emerald-900 text-emerald-200">✓ OWNED{(m.owned_count ?? 0) > 1 ? ` ×${m.owned_count}` : ''}</span>
        ) : ownState === 'preevo' ? (
          <span className="text-[10px] font-bold px-1.5 py-0.5 rounded bg-amber-900 text-amber-200">⬆ EVOLVE A PRE-EVO</span>
        ) : (
          <span className="text-[10px] font-bold px-1.5 py-0.5 rounded bg-slate-800 text-slate-400">✗ NOT OWNED</span>
        )}
      </div>

      {/* Strict legality: an illegal set shows its reasons and nothing else. */}
      {!v.legal && (
        <ul className="text-xs text-red-300 space-y-0.5">
          {v.errors.map((e, i) => <li key={i}>• {e}</li>)}
        </ul>
      )}

      {v.legal && (
        <>
          {best && (
            <div className="text-xs text-slate-300">
              Best match: <span className="text-white">{best.location}</span>
              {' · '}Lv {best.level}
              {' · '}
              <span className={best.nature_ok ? 'text-emerald-400' : 'text-amber-400'}>
                {best.nature}{best.nature_ok ? ' ✓' : ' (build wants different)'}
              </span>
              {' · '}
              <span className={best.ability_ok ? 'text-emerald-400' : 'text-amber-400'} title={m.ability_desc ?? undefined}>
                {best.ability}{best.ability_ok ? ' ✓' : ''}
              </span>
              {best.shiny && ' · ✨'}
            </div>
          )}
          {!best && ownState === 'preevo' && (
            <div className="text-xs text-amber-300">You own a pre-evolution — evolve it to get this Pokémon.</div>
          )}
          {!best && ownState === 'missing' && (
            <div className="text-xs text-slate-400">You don't own this Pokémon or any of its pre-evolutions yet.</div>
          )}

          {m.moves && m.moves.length > 0 && (
            <div className="flex flex-wrap gap-1">
              {m.moves.map((mv, i) => {
                const tag = mv.status === 'known' ? 'knows' : mv.status === 'teachable' ? 'can learn' : "can't learn"
                return (
                  <span key={i} className={`px-1.5 py-0.5 rounded text-[11px] inline-flex items-center gap-1 ${
                    mv.status === 'known' ? 'bg-emerald-900 text-emerald-200'
                    : mv.status === 'teachable' ? 'bg-sky-900 text-sky-200'
                    : 'bg-red-900 text-red-200'}`}
                    title={(mv.status === 'known' ? 'Your Pokémon already knows this'
                         : mv.status === 'teachable' ? 'Legal for this species — needs to be taught'
                         : 'Not legally learnable') + (mv.desc ? ` — ${mv.desc}` : '')}>
                    <span>{mv.move}</span>
                    <span className="opacity-60 text-[9px] uppercase tracking-wide">{tag}</span>
                  </span>
                )
              })}
            </div>
          )}

          {/* The build itself — nature / level / spread / derived stats. */}
          {m.build && (
            <div className="text-[11px] text-slate-400 space-y-0.5">
              <div>
                {m.build.nature && <span className="text-slate-300">{m.build.nature}</span>}
                {` · Lv ${m.build.level}`}
                {Object.keys(m.build.evs).length > 0 &&
                  ' · EVs ' + STATS.filter(s => m.build!.evs[s]).map(s => `${m.build!.evs[s]} ${STAT_LABEL[s]}`).join(' / ')}
                {Object.keys(m.build.ivs).length > 0 &&
                  ' · IVs ' + STATS.filter(s => m.build!.ivs[s] !== undefined).map(s => `${m.build!.ivs[s]} ${STAT_LABEL[s]}`).join(' / ')}
              </div>
              {m.build.stats && (
                <div className="flex gap-2">
                  {STATS.map(s => (
                    <span key={s} className={
                      m.build!.nature_up === s ? 'text-emerald-300'
                      : m.build!.nature_down === s ? 'text-red-300' : 'text-slate-300'}>
                      <span className="text-slate-500">{STAT_LABEL[s]}</span> {m.build!.stats![s]}
                    </span>
                  ))}
                </div>
              )}
            </div>
          )}

          {m.item && (
            <div className="text-xs">
              <span className="text-slate-400">Item: </span>
              <span className={m.item.in_bag ? 'text-emerald-300' : 'text-red-300'}>
                {m.item.name} {m.item.in_bag ? `✓ in bag (×${m.item.have_qty})` : '✗ not in bag'}
              </span>
            </div>
          )}
        </>
      )}
    </div>
  )
}

// ── Main view ─────────────────────────────────────────────────────────────────

export function BuilderView() {
  const [mode, setMode] = useState<'paste' | 'editor'>('paste')
  const [paste, setPaste] = useState('')
  const [slots, setSlots] = useState<SlotDraft[]>([emptySlot()])
  const [catalog, setCatalog] = useState<BuilderCatalog | null>(null)
  const [builds, setBuilds] = useState<Record<string, string>>({})
  const [selectedBuild, setSelectedBuild] = useState('')
  const [saveName, setSaveName] = useState('')
  const [report, setReport] = useState<BuilderReport | null>(null)
  const [busy, setBusy] = useState(false)

  const [stats, setStats] = useState<Record<number, Record<string, number>> | null>(null)

  useEffect(() => {
    builderCatalog().then(setCatalog).catch(() => toast('Could not load the species catalog', 'error'))
    builderBuilds().then(setBuilds).catch(() => {})
    baseStats().then(setStats).catch(() => {})
  }, [])

  const currentPaste = (): string => {
    if (mode === 'paste') return paste
    const sets = slots.map(slotToSet).filter((s): s is string => !!s)
    return sets.join('\n\n')
  }

  const check = async () => {
    const text = currentPaste()
    if (!text.trim()) { toast(mode === 'paste' ? 'Paste a team first' : 'Add a Pokémon first', 'error'); return }
    if (mode === 'editor') setPaste(text)   // keep the paste in sync with the design
    setBusy(true)
    try {
      setReport(await builderChecklist(text))
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Checklist failed', 'error')
    } finally {
      setBusy(false)
    }
  }

  const copyPaste = async () => {
    const text = currentPaste()
    if (!text.trim()) { toast('Nothing to copy yet', 'error'); return }
    await navigator.clipboard.writeText(text)
    toast('Copied as a Showdown paste', 'success')
  }

  const exportParty = async () => {
    try {
      const text = await builderExportParty()
      await navigator.clipboard.writeText(text)
      toast('Party copied as a Showdown paste', 'success')
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Export failed', 'error')
    }
  }

  const saveBuild = async () => {
    const name = saveName.trim()
    const text = currentPaste()
    if (!name) { toast('Give the build a name', 'error'); return }
    if (!text.trim()) { toast('Nothing to save yet', 'error'); return }
    try {
      setBuilds(await builderSaveBuild(name, text))
      setSelectedBuild(name)
      setSaveName('')
      toast(`Saved build “${name}”`, 'success')
    } catch (e) {
      toast(e instanceof Error ? e.message : 'Save failed', 'error')
    }
  }

  const loadBuild = (name: string) => {
    setSelectedBuild(name)
    if (name && builds[name] !== undefined) {
      setPaste(builds[name])
      setMode('paste')
      setReport(null)
    }
  }

  const deleteBuild = async () => {
    if (!selectedBuild) return
    if (!(await confirmDialog(
      `Delete the saved build “${selectedBuild}”? The design text will be gone (your Pokémon are untouched).`,
      { title: 'Delete build?', confirmLabel: 'Delete', danger: true },
    ))) return
    setBuilds(await builderDeleteBuild(selectedBuild))
    setSelectedBuild('')
    toast('Build deleted', 'info')
  }

  const ck = report?.checklist
  const valByKey = new Map((report?.validation.members ?? []).map((v, i) => [i, v]))

  return (
    <div className="h-full flex gap-4 p-4 overflow-hidden">
      {/* Global datalists for the editor pickers */}
      {catalog && (
        <>
          <datalist id="bv-species">
            {catalog.species.map(s => <option key={s.id} value={s.name} />)}
          </datalist>
          <datalist id="bv-items">
            {catalog.items.map(i => <option key={i} value={i} />)}
          </datalist>
        </>
      )}

      {/* Left: the design input */}
      <div className="w-[360px] flex-none flex flex-col gap-2 min-h-0">
        <div className="flex items-center justify-between">
          <div className="flex gap-0.5">
            {(['paste', 'editor'] as const).map(m => (
              <button
                key={m}
                className={`px-2.5 py-1 rounded text-xs font-semibold ${mode === m ? 'bg-blue-700 text-white' : 'text-slate-400 hover:text-white hover:bg-slate-700'}`}
                onClick={() => setMode(m)}
              >
                {m === 'paste' ? 'Paste' : 'Build a Team'}
              </button>
            ))}
          </div>
          <button
            className="text-xs px-2 py-1 rounded bg-slate-800 border border-slate-700 text-slate-300 hover:text-white hover:border-slate-500"
            onClick={exportParty}
            title="Copy your current party as a Showdown paste"
          >
            ⇪ Export party
          </button>
        </div>

        {/* Saved builds */}
        <div className="flex gap-1.5 items-center">
          <select
            className="flex-1 min-w-0 bg-slate-800 border border-slate-700 rounded px-2 py-1 text-xs"
            value={selectedBuild}
            onChange={e => loadBuild(e.target.value)}
          >
            <option value="">Saved builds…</option>
            {Object.keys(builds).sort().map(n => <option key={n} value={n}>{n}</option>)}
          </select>
          {selectedBuild && (
            <button className="text-xs px-2 py-1 rounded bg-slate-800 border border-slate-700 text-red-300 hover:text-red-200" onClick={deleteBuild}>
              Delete
            </button>
          )}
        </div>
        <div className="flex gap-1.5">
          <input
            className="flex-1 min-w-0 bg-slate-800 border border-slate-700 rounded px-2 py-1 text-xs"
            placeholder="Name this build to save it…"
            value={saveName}
            onChange={e => setSaveName(e.target.value)}
            onKeyDown={e => { if (e.key === 'Enter') saveBuild() }}
          />
          <button className="text-xs px-2.5 py-1 rounded bg-slate-800 border border-slate-700 text-slate-300 hover:text-white" onClick={saveBuild}>
            Save
          </button>
        </div>

        {mode === 'paste' ? (
          <textarea
            className="flex-1 w-full rounded-lg bg-slate-900 border border-slate-700 p-3 text-xs font-mono text-slate-200 resize-none focus:outline-none focus:border-blue-600"
            placeholder={`Paste a team in Showdown format…\n\n${SAMPLE}`}
            value={paste}
            onChange={e => setPaste(e.target.value)}
            spellCheck={false}
          />
        ) : (
          <div className="flex-1 overflow-y-auto space-y-2 pr-0.5">
            {slots.map((s, i) => (
              <SlotEditor
                key={i} slot={s} idx={i} catalog={catalog ?? { species: [], items: [], natures: [] }}
                stats={stats}
                onChange={ns => setSlots(slots.map((x, j) => j === i ? ns : x))}
                onRemove={() => setSlots(slots.filter((_, j) => j !== i))}
              />
            ))}
            {slots.length < 6 && (
              <button
                className="w-full py-1.5 rounded border border-dashed border-slate-700 text-xs text-slate-400 hover:text-white hover:border-slate-500"
                onClick={() => setSlots([...slots, emptySlot()])}
              >
                + Add Pokémon
              </button>
            )}
          </div>
        )}

        <div className="flex gap-2">
          <button
            className="flex-1 px-3 py-2 rounded bg-blue-700 hover:bg-blue-600 text-sm font-semibold disabled:opacity-50"
            onClick={check}
            disabled={busy}
          >
            {busy ? 'Checking…' : 'Check team'}
          </button>
          <button
            className="px-3 py-2 rounded bg-slate-800 border border-slate-700 text-sm text-slate-300 hover:text-white"
            onClick={copyPaste}
            title="Copy the current design as a Showdown / Pokepaste text"
          >
            Copy
          </button>
          {mode === 'paste' && (
            <button
              className="px-3 py-2 rounded bg-slate-800 border border-slate-700 text-sm text-slate-300 hover:text-white"
              onClick={() => setPaste(SAMPLE)}
              title="Fill in an example set"
            >
              Example
            </button>
          )}
        </div>
        <p className="text-[11px] text-slate-500 leading-snug">
          Designs are checked strictly against Unbound's real learnsets, abilities and EV rules,
          then compared with what you own (party, boxes, vault) and your bag. Nothing here ever
          modifies your save.
        </p>
      </div>

      {/* Right: the report */}
      <div className="flex-1 overflow-y-auto space-y-4 pr-1">
        {!report && (
          <div className="h-full flex items-center justify-center text-sm text-slate-500">
            {mode === 'paste'
              ? 'Paste a Showdown team on the left and hit “Check team”.'
              : 'Build a team on the left — every picker only offers legal choices — then hit “Check team”.'}
          </div>
        )}

        {report && ck && (
          <>
            {/* Summary banner */}
            <div className="rounded-lg bg-slate-900 border border-slate-700 p-3 flex items-center gap-4 text-sm">
              <div><span className="text-2xl font-black text-white">{ck.summary.owned_outright}</span><span className="text-slate-400"> / {ck.summary.team_size} owned</span></div>
              <div className="text-slate-400">{ck.summary.ownable} of {ck.summary.team_size} obtainable with what you have</div>
              {ck.summary.need_to_obtain.length > 0 && (
                <div className="text-amber-300 text-xs">Still need: {ck.summary.need_to_obtain.join(', ')}</div>
              )}
              {!report.validation.legal && (
                <div className="text-red-300 text-xs font-semibold">Some sets are illegal — fix them to trust this checklist.</div>
              )}
            </div>

            {/* Member cards */}
            <div className="grid grid-cols-1 xl:grid-cols-2 gap-3">
              {ck.members.map((m, i) => (
                <MemberCard key={i} m={m} v={valByKey.get(i) ?? { species: m.species, nickname: m.nickname, legal: m.legal, errors: [] }} />
              ))}
            </div>

            {/* Coverage */}
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
              <div className="rounded-lg bg-slate-900 border border-slate-700 p-3 space-y-2">
                <h3 className="text-xs font-bold text-slate-300 uppercase tracking-wider">Offensive coverage</h3>
                <div className="text-xs text-slate-400">Attacking types: {report.offensive.attacking_types.length
                  ? <span className="inline-flex flex-wrap gap-1 ml-1 align-middle">{report.offensive.attacking_types.map(t => <TypeChip key={t} t={t} />)}</span>
                  : '(no damaging moves)'}</div>
                {report.offensive.super_effective_holes.length > 0 ? (
                  <div className="text-xs text-slate-400">No super-effective hit on:{' '}
                    <span className="inline-flex flex-wrap gap-1 ml-1 align-middle">
                      {report.offensive.super_effective_holes.map(t => <TypeChip key={t} t={t} />)}
                    </span>
                  </div>
                ) : (
                  <div className="text-xs text-emerald-300">Every type is hit super-effectively. ✓</div>
                )}
              </div>
              <div className="rounded-lg bg-slate-900 border border-slate-700 p-3 space-y-2">
                <h3 className="text-xs font-bold text-slate-300 uppercase tracking-wider">Defense</h3>
                {report.defensive.shared_weaknesses.length > 0 ? (
                  <div className="text-xs text-slate-400">3+ members weak to:{' '}
                    <span className="inline-flex flex-wrap gap-1 ml-1 align-middle">
                      {report.defensive.shared_weaknesses.map(t => (
                        <span key={t} className="inline-flex items-center gap-1">
                          <TypeChip t={t} /><span className="text-slate-500">×{report.defensive.weak_counts[t]}</span>
                        </span>
                      ))}
                    </span>
                  </div>
                ) : (
                  <div className="text-xs text-emerald-300">No weakness shared by 3+ members. ✓</div>
                )}
                <div className="space-y-1">
                  {report.defensive.members.map((d, i) => (
                    <div key={i} className="text-[11px] text-slate-400 flex items-center gap-1 flex-wrap">
                      <span className="text-slate-300 w-24 truncate">{d.species}</span>
                      {d.weak.length > 0 && <>weak: {d.weak.map(t => <TypeChip key={t} t={t} />)}</>}
                      {d.immune.length > 0 && <span className="ml-1">immune: {d.immune.map(t => <TypeChip key={t} t={t} />)}</span>}
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </>
        )}
      </div>
    </div>
  )
}
