import type { SaveData, VaultBox, TradeSecondaryStatus, Pokemon } from '../types/pokemon'

async function request<T>(url: string, options?: RequestInit): Promise<T> {
  const resp = await fetch(url, options)
  const data = await resp.json()
  if (!resp.ok || data.error) throw new Error(data.error || `HTTP ${resp.status}`)
  return data as T
}

// ── Save ──────────────────────────────────────────────────────────────────────

export async function loadSave(file: File): Promise<{ save: SaveData; vaultRolledBack: string[]; vaultLost: string[] }> {
  const form = new FormData()
  form.append('save', file)
  const data = await request<{ save: SaveData; vault_rolled_back?: string[]; vault_lost?: string[] }>(
    '/api/load', { method: 'POST', body: form })
  return { save: data.save, vaultRolledBack: data.vault_rolled_back ?? [], vaultLost: data.vault_lost ?? [] }
}

// Restore vault mons flagged as lost (in a prior output's vault, gone since, and
// not in this save). Additive and conserving. Returns the restored names.
export async function recoverLostVault(): Promise<string[]> {
  return (await request<{ restored: string[] }>('/api/vault/recover_lost', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}',
  })).restored
}

// ── Unified search (save + vault) ───────────────────────────────────────────────

export interface SearchResult {
  area: 'party' | 'box' | 'preset' | 'vault'
  box: number | null
  boxName: string
  slot: number
  mon: { pid: number; species: number; name: string; nick: string; level: number; shiny: boolean; item: string | null }
}

export async function searchMons(q: string): Promise<SearchResult[]> {
  return (await request<{ results: SearchResult[] }>(`/api/search?q=${encodeURIComponent(q)}`)).results
}

// ── Durability: automatic backups ───────────────────────────────────────────────

export interface BackupEntry { file: string; size: number; mtime: number }

export async function listBackups(): Promise<BackupEntry[]> {
  return (await request<{ backups: BackupEntry[] }>('/api/backups')).backups
}

// ── Save time machine ──────────────────────────────────────────────────────────

export interface DiffMon { pid: number; species: number; name: string; level: number; shiny: boolean; item: string; loc: string }
export interface DiffChange { name: string; from: string | number | null; to: string | number | null }
export interface SaveDiff {
  added: DiffMon[]
  removed: DiffMon[]
  moved: { name: string; from: string; to: string }[]
  item_changes: DiffChange[]
  level_changes: DiffChange[]
  bag: DiffChange[]
  box_renames: { box: number; from: string; to: string }[]
  trainer: { field: string; from: string | number; to: string | number }[]
}
export interface DiffSideInfo { label: string; trainer: { name?: string; tid?: number }; mons: number }

export async function diffBackup(a: string, b = 'current'):
  Promise<{ a: DiffSideInfo; b: DiffSideInfo; diff: SaveDiff }> {
  return request(`/api/backups/diff?a=${encodeURIComponent(a)}&b=${encodeURIComponent(b)}`)
}

export async function loadBackup(file: string): Promise<{ save: SaveData; filename: string; vaultRolledBack: string[] }> {
  const d = await request<{ save: SaveData; filename: string; vault_rolled_back?: string[] }>(
    '/api/backups/load', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ file }) })
  return { save: d.save, filename: d.filename, vaultRolledBack: d.vault_rolled_back ?? [] }
}

export async function undo(): Promise<SaveData> {
  const data = await request<{ ok: boolean; save: SaveData }>('/api/undo', { method: 'POST' })
  return data.save
}

export async function currentSave(): Promise<SaveData> {
  const data = await request<{ ok: boolean; save: SaveData }>('/api/current_save')
  return data.save
}

// Thrown when the pre-download integrity check refuses to produce a broken save.
// Carries the copy-pasteable diagnostic report for a GitHub issue.
export class IntegrityError extends Error {
  report: string
  constructor(message: string, report: string) { super(message); this.report = report }
}

export async function downloadSave(force = false): Promise<Blob> {
  const resp = await fetch('/api/download' + (force ? '?force=1' : ''))
  if (resp.status === 422) {
    const data = await resp.json().catch(() => ({}))
    throw new IntegrityError(data.error || 'Integrity check failed', data.report || '')
  }
  if (!resp.ok) throw new Error('Download failed')
  return resp.blob()
}

// ── Moves ─────────────────────────────────────────────────────────────────────

interface MoveEntry { from: { box: number | string; slot: number }; to: { box: number | string; slot: number } }

export async function movePokemon(moves: MoveEntry[]): Promise<SaveData> {
  const data = await request<{ save: SaveData }>('/api/move', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ moves }),
  })
  return data.save
}

// ── Sort ──────────────────────────────────────────────────────────────────────

// Rename a PC box (1-24). Names are capped at 8 chars by the save format.
export async function renameBox(box: number, name: string): Promise<SaveData> {
  const data = await request<{ save: SaveData }>('/api/box/rename', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ box, name }),
  })
  return data.save
}

export async function sortPC(sortMode: string, scope: string, currentBox: number, reserveBoxes: number): Promise<SaveData> {
  const data = await request<{ save: SaveData }>('/api/sort', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ sort_mode: sortMode, scope, current_box: currentBox, reserve_boxes: reserveBoxes }),
  })
  return data.save
}

// ── Release ───────────────────────────────────────────────────────────────────

export async function releasePokemon(items: { box: number | string; slot: number; vault?: boolean }[]): Promise<SaveData> {
  const data = await request<{ save: SaveData }>('/api/release', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ items }),
  })
  return data.save
}

// ── Vault ─────────────────────────────────────────────────────────────────────

export async function loadVault(): Promise<VaultBox[]> {
  const data = await request<{ cloud: VaultBox[] }>('/api/vault/boxes')
  return data.cloud
}

export async function vaultDeposit(
  fromBox: number | string, fromSlot: number,
  toVaultBox: number, toVaultSlot: number
): Promise<{ save: SaveData; vault: VaultBox[] }> {
  const data = await request<{ save: SaveData; cloud: VaultBox[] }>('/api/vault/deposit', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ from_box: fromBox, from_slot: fromSlot, to_vault_box: toVaultBox, to_vault_slot: toVaultSlot }),
  })
  return { save: data.save, vault: data.cloud }
}

export async function vaultWithdraw(
  fromVaultBox: number, fromVaultSlot: number,
  toBox: number | string, toSlot: number
): Promise<{ save: SaveData; vault: VaultBox[] }> {
  const data = await request<{ save: SaveData; cloud: VaultBox[] }>('/api/vault/withdraw', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ from_vault_box: fromVaultBox, from_vault_slot: fromVaultSlot, to_box: toBox, to_slot: toSlot }),
  })
  return { save: data.save, vault: data.cloud }
}

export async function vaultMove(
  fromBox: number, fromSlot: number,
  toBox: number, toSlot: number
): Promise<VaultBox[]> {
  const data = await request<{ cloud: VaultBox[] }>('/api/vault/move', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ from_box: fromBox, from_slot: fromSlot, to_box: toBox, to_slot: toSlot }),
  })
  return data.cloud
}

export async function vaultBatchDeposit(
  items: Array<{ from_box: number | string; from_slot: number; to_vault_box: number; to_vault_slot: number }>
): Promise<{ save: SaveData; vault: VaultBox[] }> {
  const data = await request<{ save: SaveData; cloud: VaultBox[] }>('/api/vault/batch_deposit', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ items }),
  })
  return { save: data.save, vault: data.cloud }
}

export async function vaultBatchMove(moves: Array<{ from_box: number; from_slot: number; to_box: number; to_slot: number }>): Promise<VaultBox[]> {
  const data = await request<{ ok: boolean; cloud: VaultBox[] }>('/api/vault/batch_move', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ moves }),
  })
  return data.cloud
}

export async function vaultSort(mode: string, scope: string, box?: number): Promise<VaultBox[]> {
  const data = await request<{ ok: boolean; cloud: VaultBox[] }>('/api/vault/sort', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ mode, scope, box }),
  })
  return data.cloud
}

export async function vaultRename(box: number, name: string): Promise<VaultBox[]> {
  const data = await request<{ cloud: VaultBox[] }>('/api/vault/rename', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ box, name }),
  })
  return data.cloud
}

export async function vaultRelease(items: { vault_box: number; vault_slot: number }[]): Promise<VaultBox[]> {
  const data = await request<{ cloud: VaultBox[] }>('/api/vault/release', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ items }),
  })
  return data.cloud
}

// ── Trade ─────────────────────────────────────────────────────────────────────

export async function tradeSecondaryStatus(): Promise<TradeSecondaryStatus> {
  const data = await request<{ loaded: boolean; trainer?: Trainer_; save?: SaveData; filename?: string }>('/api/trade/secondary_status')
  return {
    loaded: data.loaded,
    save: data.save,
    trainer: data.trainer as unknown as import('../types/pokemon').Trainer,
    filename: data.filename,
  }
}

interface Trainer_ {
  name: string;
  gender: string;
  tid: number;
  playtime: string;
  money: string;
  badges: number;
  boxes?: import('../types/pokemon').Box[];
  party?: (Pokemon | null)[];
}

export async function loadSecondary(file: File): Promise<{ ok: boolean; save: string; trainer: string; filename: string; shared_vault?: boolean }> {
  const form = new FormData()
  form.append('save', file)
  return request<{ ok: boolean; save: string; trainer: string; filename: string; shared_vault?: boolean }>('/api/trade/load_secondary', { method: 'POST', body: form })
}

export async function unloadSecondary(): Promise<void> {
  await request('/api/trade/unload_secondary', { method: 'POST' })
}

export type TradeDirection =
  | 'primary_to_secondary'
  | 'primary_to_secondary_vault'
  | 'secondary_to_primary'
  | 'secondary_to_primary_vault'

export async function tradeTransfer(params: {
  direction: TradeDirection;
  from_box: number | string;
  from_slot: number;
  to_box: number | string;
  to_slot: number;
  from_vault?: boolean;
}): Promise<{ ok: boolean }> {
  return request<{ ok: boolean }>('/api/trade/transfer', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(params),
  })
}

export async function tradeSwap(params: {
  pri_box: number | string;
  pri_slot: number;
  sec_box: number | string;
  sec_slot: number;
  pri_vault?: boolean;
  sec_vault?: boolean;
}): Promise<{ ok: boolean; primary: SaveData; secondary: SaveData }> {
  return request<{ ok: boolean; primary: SaveData; secondary: SaveData }>('/api/trade/swap', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(params),
  })
}

export async function tradeVaultData(): Promise<{ primary: VaultBox[]; secondary: VaultBox[] }> {
  return request<{ ok: boolean; primary: VaultBox[]; secondary: VaultBox[] }>('/api/trade/vault')
}

// POST an endpoint that streams a .sav and trigger a browser download. Honours the
// pre-download integrity gate (422 -> IntegrityError with a report) and ?force=1.
async function downloadFromPost(url: string, fallbackName: string, force: boolean): Promise<void> {
  const resp = await fetch(url + (force ? '?force=1' : ''), { method: 'POST' })
  if (resp.status === 422) {
    const d = await resp.json().catch(() => ({}))
    throw new IntegrityError(d.error || 'Integrity check failed', d.report || '')
  }
  if (!resp.ok) {
    const d = await resp.json().catch(() => ({} as { error?: string }))
    throw new Error(d.error || 'Download failed')
  }
  const blob = await resp.blob()
  const cd = resp.headers.get('Content-Disposition') || ''
  const m = /filename="?([^"]+)"?/.exec(cd)
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = m ? m[1] : fallbackName
  a.click()
}

export async function savePrimary(force = false): Promise<void> {
  return downloadFromPost('/api/trade/save_primary', 'primary.sav', force)
}

export async function saveSecondary(force = false): Promise<void> {
  return downloadFromPost('/api/trade/save_secondary', 'secondary.sav', force)
}

// ── Species / Dex ─────────────────────────────────────────────────────────────

export async function speciesTypes(): Promise<Record<string, string[]>> {
  const resp = await fetch('/species_types.json')
  return resp.json()
}

export async function speciesToNational(): Promise<Record<string, number>> {
  const resp = await fetch('/species_to_national.json')
  return resp.json()
}

export async function speciesList(): Promise<unknown[]> {
  const resp = await fetch('/dex_species.json')
  return resp.json()
}

export async function evoTable(): Promise<Record<string, number[]>> {
  const data = await request<{ ok: boolean; evo_table: Record<string, number[]> }>('/api/evo_table')
  return data.evo_table
}

export interface DexSpeciesEntry { name: string; national: number; borrius: number }

export async function dexSpeciesJson(): Promise<Record<string, DexSpeciesEntry>> {
  const resp = await fetch('/dex_species.json')
  return resp.json()
}

export async function baseStats(): Promise<Record<number, Record<string, number>>> {
  const resp = await fetch('/species_base_stats.json')
  return resp.json()
}

export async function dexFlags(): Promise<{ seen: number[]; caught: number[] }> {
  const data = await request<{ ok: boolean; seen: number[]; caught: number[] }>('/api/dex_flags')
  return { seen: data.seen, caught: data.caught }
}

// species_id -> count physically owned (save + vault), for the Living Dex tracker.
export async function ownedSpecies(): Promise<Record<number, number>> {
  return (await request<{ owned: Record<number, number> }>('/api/owned_species')).owned
}

// ── Bulk move ─────────────────────────────────────────────────────────────────

export async function moveToBox(items: { box: number | string; slot: number }[], targetBox: number): Promise<SaveData> {
  const data = await request<{ ok: boolean; save: SaveData }>('/api/move_to_box', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ items, target_box: targetBox }),
  })
  return data.save
}

// ── File downloads ────────────────────────────────────────────────────────────

async function downloadFile(url: string, filename: string): Promise<void> {
  const resp = await fetch(url)
  if (!resp.ok) throw new Error(`Download failed: ${resp.status}`)
  const blob = await resp.blob()
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = filename
  a.click()
  URL.revokeObjectURL(a.href)
}

export async function exportExcel(): Promise<void> {
  return downloadFile('/api/export_excel', 'pokemon_save.xlsx')
}

export async function exportEvolutions(): Promise<void> {
  return downloadFile('/api/export_evolutions', 'pending_evolutions.xlsx')
}

export async function checkPortaPc(): Promise<boolean> {
  const data = await request<{ ok: boolean; has_porta_pc: boolean }>('/api/has_porta_pc')
  return data.has_porta_pc
}

// ── Recent saves ──────────────────────────────────────────────────────────────

export interface RecentSave { path: string; name: string; trainer: string; tid: number }

export async function recentSaves(): Promise<RecentSave[]> {
  const data = await request<{ ok: boolean; saves: RecentSave[] }>('/api/recent_saves')
  return data.saves
}

export async function loadRecent(path: string): Promise<SaveData> {
  const data = await request<{ ok: boolean; save: SaveData }>('/api/load_recent', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ path }),
  })
  return data.save
}

export interface UpdateInfo {
  current: string
  latest?: string
  up_to_date: boolean
  release_url?: string
  error?: string
}

export async function checkUpdate(): Promise<UpdateInfo> {
  return request<UpdateInfo>('/api/check_update')
}

// ── Items ─────────────────────────────────────────────────────────────────────

export interface BagItem { id: number; name: string; qty: number; icon: string | null; pocket?: 'main' | 'berry' }

export async function listItems(): Promise<BagItem[]> {
  return (await request<{ items: BagItem[] }>('/api/items')).items
}

// Equip an item from the bag onto a Pokémon, or remove its held item back to the
// bag. Both conserve items (nothing is created or destroyed). Returns the updated
// save and the updated bag.
export async function setHeldItem(
  pid: number, action: 'equip' | 'remove', itemId?: number,
): Promise<{ save: SaveData; items: BagItem[] }> {
  return request<{ save: SaveData; items: BagItem[] }>('/api/mon/item', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ pid, action, item_id: itemId ?? 0 }),
  })
}

// Same as setHeldItem but for a Pokémon sitting in the Vault. The vault-side
// change is staged and commits with the bag on Download Save (transactional), so
// nothing desyncs if the save is never downloaded. Returns save, bag, and vault.
export async function setVaultHeldItem(
  pid: number, action: 'equip' | 'remove', itemId?: number,
): Promise<{ save: SaveData; items: BagItem[]; cloud: VaultBox[] }> {
  return request<{ save: SaveData; items: BagItem[]; cloud: VaultBox[] }>('/api/vault/item', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ pid, action, item_id: itemId ?? 0 }),
  })
}

// ── Saved teams ───────────────────────────────────────────────────────────────

export interface TeamMember { pid: number; name: string; item_id?: number; item?: string }
export type Teams = Record<string, TeamMember[]>   // team name -> party members

export async function teamList(): Promise<Teams> {
  return (await request<{ teams: Teams }>('/api/team/list')).teams
}

export async function teamSave(name: string): Promise<Teams> {
  return (await request<{ teams: Teams }>('/api/team/save', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name }),
  })).teams
}

export async function teamDelete(name: string): Promise<Teams> {
  return (await request<{ teams: Teams }>('/api/team/delete', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name }),
  })).teams
}

export async function teamLoad(name: string): Promise<{ save: SaveData; missing: string[]; item_warnings: string[] }> {
  return request<{ save: SaveData; missing: string[]; item_warnings: string[] }>('/api/team/load', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name }),
  })
}

export interface Preferences {
  list_view: boolean
  spoilers_on: boolean
  shiny_toggle: boolean
  show_preset_box: boolean
  confirm_move: boolean
  confirm_release: boolean
  show_all_evos: boolean
  return_items_to_bag: boolean
  sort_named_boxes: boolean
  vault_box_count: number
}

export async function getPreferences(): Promise<Preferences> {
  return request<Preferences>('/api/preferences')
}

export async function setPreferences(prefs: Partial<Preferences>): Promise<Preferences> {
  return request<Preferences>('/api/preferences', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(prefs),
  })
}

// ── Team builder (read-only planning: design vs. what you own) ────────────────

export interface BuilderMemberValidation { species: string; nickname: string | null; legal: boolean; errors: string[] }
export interface BuilderValidation { legal: boolean; members: BuilderMemberValidation[] }
export interface BuilderOffense {
  attacking_types: string[]
  by_defending_type: Record<string, number>
  super_effective_holes: string[]
}
export interface BuilderDefenseMember { species: string; types: string[]; weak: string[]; resist: string[]; immune: string[] }
export interface BuilderDefense { members: BuilderDefenseMember[]; shared_weaknesses: string[]; weak_counts: Record<string, number> }
export interface BuilderMoveRow { move: string; status: 'known' | 'teachable' | 'illegal'; desc?: string | null }
export interface BuilderBestMatch {
  pid: number; location: string; level: number; nature: string; ability: string
  item: string | null; shiny: boolean; nature_ok: boolean; ability_ok: boolean
}
export interface BuilderBuildSpread {
  level: number
  nature: string | null
  ability: string | null
  evs: Record<string, number>
  ivs: Record<string, number>
  stats: Record<string, number> | null
  nature_up?: string | null
  nature_down?: string | null
}
export interface BuilderChecklistMember {
  species: string; nickname: string | null; legal: boolean
  owned: boolean; owned_count?: number; via_preevo?: number[]
  best_match?: BuilderBestMatch | null
  ability_desc?: string | null
  moves?: BuilderMoveRow[]
  item?: { name: string; needed: boolean; in_bag: boolean; have_qty: number } | null
  build?: BuilderBuildSpread
}
export interface BuilderChecklist {
  members: BuilderChecklistMember[]
  summary: { team_size: number; ownable: number; owned_outright: number; need_to_obtain: string[] }
}
export interface BuilderReport {
  validation: BuilderValidation
  checklist?: BuilderChecklist
  offensive: BuilderOffense
  defensive: BuilderDefense
}

export async function builderValidate(paste: string): Promise<BuilderReport> {
  return request<BuilderReport>('/api/builder/validate', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ paste }),
  })
}

export async function builderChecklist(paste: string): Promise<BuilderReport> {
  return request<BuilderReport>('/api/builder/checklist', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ paste }),
  })
}

export async function builderExportParty(pids?: number[]): Promise<string> {
  return (await request<{ paste: string }>('/api/builder/export', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(pids ? { pids } : {}),
  })).paste
}

export interface BuilderCatalog {
  species: { id: number; name: string }[]
  items: string[]
  natures: string[]
}
export interface BuilderSpeciesOptions {
  species_id: number
  abilities: string[]
  moves: { id: number; name: string; type: string; power: number; split: string; desc?: string | null }[]
  types: string[]
}

export async function builderCatalog(): Promise<BuilderCatalog> {
  return request<BuilderCatalog>('/api/builder/catalog')
}

export async function builderSpeciesOptions(species: string | number): Promise<BuilderSpeciesOptions> {
  return request<BuilderSpeciesOptions>(`/api/builder/species_options?species=${encodeURIComponent(species)}`)
}

export async function builderBuilds(): Promise<Record<string, string>> {
  return (await request<{ builds: Record<string, string> }>('/api/builder/builds')).builds
}

export async function builderSaveBuild(name: string, paste: string): Promise<Record<string, string>> {
  return (await request<{ builds: Record<string, string> }>('/api/builder/builds/save', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name, paste }),
  })).builds
}

export async function builderDeleteBuild(name: string): Promise<Record<string, string>> {
  return (await request<{ builds: Record<string, string> }>('/api/builder/builds/delete', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name }),
  })).builds
}
