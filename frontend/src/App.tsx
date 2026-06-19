import { useState, useEffect } from 'react'
import type { SaveData, NavTab, BankFocus, VaultFocus } from './types/pokemon'
import { loadSave, downloadSave, checkPortaPc, checkUpdate, type UpdateInfo,
  listBackups, loadBackup, recoverLostVault, IntegrityError, type BackupEntry, type SearchResult } from './api/client'
import { toastError } from './lib/toast'
import { confirmDialog } from './lib/confirm'
import { SearchOverlay } from './components/SearchOverlay'
import { TimeMachineModal } from './components/TimeMachineModal'
import { IntegrityReportModal } from './components/IntegrityReportModal'
import { BankView } from './views/BankView'
import { DexView } from './views/DexView'
import { VaultView } from './views/VaultView'
import { TradeView } from './views/TradeView'
import { SettingsView } from './views/SettingsView'
import { ItemsView } from './views/ItemsView'
import { BuilderView } from './views/BuilderView'

export default function App() {
  const [saveData, setSaveData] = useState<SaveData | null>(null)
  const [hasChanges, setHasChanges] = useState(false)
  const [activeTab, setActiveTab] = useState<NavTab>('bank')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [dragActive, setDragActive] = useState(false)
  const [hasPortaPc, setHasPortaPc] = useState(false)
  const [vaultNotice, setVaultNotice] = useState<string[]>([])
  const [vaultLost, setVaultLost] = useState<string[]>([])
  const [vaultRecovered, setVaultRecovered] = useState<string[] | null>(null)
  const [updateInfo, setUpdateInfo] = useState<UpdateInfo | null>(null)
  const [checkingUpdate, setCheckingUpdate] = useState(false)
  const [backups, setBackups] = useState<BackupEntry[] | null>(null)
  const [searchOpen, setSearchOpen] = useState(false)
  const [timeMachineOpen, setTimeMachineOpen] = useState(false)
  const [bankFocus, setBankFocus] = useState<BankFocus | null>(null)
  const [vaultFocus, setVaultFocus] = useState<VaultFocus | null>(null)
  const [integrityReport, setIntegrityReport] = useState<{ message: string; report: string } | null>(null)

  // ⌘K / Ctrl+K opens unified search (once a save is loaded).
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        if (saveData) setSearchOpen(o => !o)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [saveData])

  function handleJump(r: SearchResult) {
    setSearchOpen(false)
    if (r.area === 'vault') {
      setActiveTab('vault')
      setVaultFocus({ box: r.box ?? 1, slot: r.slot, pid: r.mon.pid, nonce: Date.now() })
    } else {
      setActiveTab('bank')
      setBankFocus({ area: r.area, box: r.box, slot: r.slot, pid: r.mon.pid, nonce: Date.now() })
    }
  }

  async function handleRecoverLost() {
    try {
      const restored = await recoverLostVault()
      setVaultLost([])
      setVaultRecovered(restored)
    } catch (err) {
      setError((err as Error).message || 'Recovery failed')
    }
  }

  function adoptLoaded(save: SaveData, vaultRolledBack: string[]) {
    setSaveData(save)
    setHasChanges(false)
    setVaultNotice(vaultRolledBack)
    checkPortaPc().then(setHasPortaPc).catch(() => setHasPortaPc(false))
  }

  async function handleRestoreBackup(file: string) {
    setLoading(true); setError('')
    try {
      const { save, vaultRolledBack } = await loadBackup(file)
      adoptLoaded(save, vaultRolledBack)
    } catch (err) {
      setError((err as Error).message || 'Restore failed')
    } finally { setLoading(false) }
  }

  function timeAgo(iso: string | null): string {
    if (!iso) return ''
    const secs = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000)
    if (secs < 90) return 'just now'
    if (secs < 3600) return `${Math.round(secs / 60)} min ago`
    if (secs < 86400) return `${Math.round(secs / 3600)} h ago`
    return `${Math.round(secs / 86400)} d ago`
  }

  async function handleCheckUpdate() {
    setCheckingUpdate(true)
    setUpdateInfo(null)
    try {
      const info = await checkUpdate()
      setUpdateInfo(info)
    } catch {
      setUpdateInfo({ current: '', up_to_date: false, error: 'Could not reach GitHub' })
    } finally {
      setCheckingUpdate(false)
    }
  }

  function handleSaveUpdate(updated: SaveData) {
    setSaveData(updated)
    setHasChanges(true)
  }

  async function handleFile(file: File) {
    setLoading(true)
    setError('')
    try {
      const { save, vaultRolledBack, vaultLost } = await loadSave(file)
      setSaveData(save)
      setHasChanges(false)
      setVaultNotice(vaultRolledBack)
      setVaultLost(vaultLost)
      setVaultRecovered(null)
      checkPortaPc().then(setHasPortaPc).catch(() => setHasPortaPc(false))
    } catch (err) {
      setError((err as Error).message || 'Failed to load save')
    } finally {
      setLoading(false)
    }
  }

  async function handleDownload(force = false) {
    try {
      const blob = await downloadSave(force)
      const a = document.createElement('a')
      a.href = URL.createObjectURL(blob)
      a.download = 'save_modified.sav'
      a.click()
      setHasChanges(false)
      setIntegrityReport(null)
    } catch (err) {
      if (err instanceof IntegrityError) {
        setIntegrityReport({ message: err.message, report: err.report })
      } else {
        toastError('Download failed')
      }
    }
  }

  async function handleLoadNew() {
    if (hasChanges && !(await confirmDialog('You have unsaved changes. Load a new save anyway?',
      { title: 'Unsaved changes', confirmLabel: 'Load new', danger: true }))) return
    setSaveData(null)
    setHasChanges(false)
    setHasPortaPc(false)
    setVaultNotice([])
  }

  // Upload screen
  if (!saveData) {
    return (
      <div className="bg-slate-950 text-white h-screen flex flex-col items-center justify-center gap-6">
        <div className="text-center">
          <div className="text-3xl font-black tracking-widest text-white">
            UNBOUND<span className="text-blue-400">BANK</span>
          </div>
          <div className="text-slate-500 text-xs mt-1">v3.0</div>
        </div>

        <div
          className={`
            border-2 border-dashed rounded-xl p-10 w-80 text-center cursor-pointer transition-colors
            ${dragActive ? 'border-blue-400 bg-blue-900/20' : 'border-slate-600 hover:border-slate-500 bg-slate-900'}
          `}
          onClick={() => document.getElementById('file-input')?.click()}
          onDragOver={e => { e.preventDefault(); setDragActive(true) }}
          onDragLeave={() => setDragActive(false)}
          onDrop={e => {
            e.preventDefault()
            setDragActive(false)
            const file = e.dataTransfer.files[0]
            if (file) handleFile(file)
          }}
        >
          <div className="text-4xl mb-3">💾</div>
          <h2 className="text-white font-bold text-lg mb-1">Drop Save File</h2>
          <p className="text-slate-400 text-sm">
            Drag & drop your .sav file here<br />or click to browse
          </p>
          <input
            id="file-input"
            type="file"
            accept=".sav,.sa1,.sa2,.sa3,.sa4,.srm,.SaveRAM"
            className="hidden"
            onChange={e => { if (e.target.files?.[0]) handleFile(e.target.files[0]) }}
          />
        </div>

        {error && <div className="text-red-400 text-sm">{error}</div>}
        {loading && <div className="text-slate-400 text-sm animate-pulse">LOADING...</div>}

        {/* Restore a backup (pristine save + paired vault snapshot) auto-kept on load. */}
        <div className="w-80 text-center">
          {backups === null ? (
            <button
              className="text-xs text-slate-500 hover:text-slate-300 underline"
              onClick={() => listBackups().then(setBackups).catch(() => setBackups([]))}
            >
              Restore a backup…
            </button>
          ) : backups.length === 0 ? (
            <div className="text-xs text-slate-600">No backups yet — they're saved automatically when you load.</div>
          ) : (
            <div className="rounded-lg border border-slate-700 bg-slate-900 p-2 text-left max-h-44 overflow-auto">
              <div className="text-[10px] uppercase tracking-wider text-slate-500 px-1 pb-1">Automatic backups</div>
              <div className="text-[10px] text-slate-500 px-1 pb-1">Restores your save <span className="text-slate-400">and vault</span> to that point.</div>
              {backups.map(b => (
                <button
                  key={b.file}
                  className="flex items-center gap-2 w-full px-2 py-1 rounded hover:bg-slate-800 text-left"
                  onClick={() => handleRestoreBackup(b.file)}
                  title={b.file}
                >
                  <span className="text-xs text-slate-200 flex-1 truncate">{b.file.replace(/\.sav$/, '')}</span>
                  <span className="text-[10px] text-slate-500 flex-none">{timeAgo(new Date(b.mtime * 1000).toISOString())}</span>
                </button>
              ))}
            </div>
          )}
        </div>
      </div>
    )
  }

  const t = saveData.trainer

  const NAV_TABS: { key: NavTab; label: string }[] = [
    { key: 'bank',  label: 'Bank' },
    { key: 'dex',   label: 'Pokédex' },
    { key: 'vault', label: 'Vault' },
    { key: 'trade', label: 'Trade' },
    { key: 'items', label: 'Items' },
    { key: 'builder', label: 'Builder' },
    { key: 'settings', label: 'Settings' },
  ]

  return (
    <div className="bg-slate-950 text-white h-screen flex flex-col overflow-hidden">
      {/* Header */}
      <header className="flex items-center gap-3 px-4 py-2 bg-slate-900 border-b border-slate-700 flex-none">
        {/* Logo */}
        <div className="text-base font-black tracking-widest mr-2 flex-none">
          UNBOUND<span className="text-blue-400">BANK</span>
        </div>

        {/* Nav tabs */}
        <nav className="flex gap-0.5">
          {NAV_TABS.map(({ key, label }) => (
            <button
              key={key}
              className={`px-3 py-1.5 rounded text-xs font-semibold transition-colors ${activeTab === key ? 'bg-blue-700 text-white' : 'text-slate-400 hover:text-white hover:bg-slate-700'}`}
              onClick={() => setActiveTab(key)}
            >
              {label}
            </button>
          ))}
        </nav>

        {/* Unified search */}
        <button
          className="flex items-center gap-1.5 px-2.5 py-1.5 rounded text-xs bg-slate-800 border border-slate-700 text-slate-400 hover:text-white hover:border-slate-600 transition-colors"
          onClick={() => setSearchOpen(true)}
          title="Find a Pokémon anywhere (⌘K / Ctrl+K)"
        >
          🔍 <span className="hidden sm:inline">Find</span>
          <kbd className="hidden md:inline text-[10px] text-slate-500 border border-slate-700 rounded px-1 ml-0.5">⌘K</kbd>
        </button>

        {/* Save time machine */}
        <button
          className="flex items-center gap-1.5 px-2.5 py-1.5 rounded text-xs bg-slate-800 border border-slate-700 text-slate-400 hover:text-white hover:border-slate-600 transition-colors"
          onClick={() => setTimeMachineOpen(true)}
          title="Browse your save's backup history and see what changed"
        >
          🕰 <span className="hidden sm:inline">History</span>
        </button>

        <div className="flex-1" />

        {/* Trainer info */}
        <div className="flex items-center gap-3 text-xs text-slate-300">
          <TrainerStat label="Trainer" value={`${t.name} ${t.gender}`} />
          <TrainerStat label="ID" value={String(t.tid).padStart(5, '0')} />
          <TrainerStat label="Money" value={t.money} />
          <TrainerStat label="Badges" value={String(t.badges)} />
          <TrainerStat label="Time" value={t.playtime} />
        </div>

        {/* Unsaved badge */}
        {hasChanges && (
          <span className="px-2 py-0.5 rounded bg-amber-600 text-white text-[10px] font-bold uppercase tracking-wider">
            Unsaved
          </span>
        )}

        {/* Update check */}
        <div className="flex items-center gap-1.5">
          <button
            className="px-2 py-1 rounded text-xs bg-slate-700 border border-slate-600 text-slate-400 hover:bg-slate-600 transition-colors disabled:opacity-50"
            onClick={handleCheckUpdate}
            disabled={checkingUpdate}
            title="Check for a newer release on GitHub"
          >
            {checkingUpdate ? '...' : 'Check for Updates'}
          </button>
          {updateInfo && !updateInfo.error && updateInfo.up_to_date && (
            <span className="text-[10px] text-emerald-400">v{updateInfo.current} ✓ Up to date</span>
          )}
          {updateInfo && !updateInfo.error && !updateInfo.up_to_date && (
            <a
              href={updateInfo.release_url}
              target="_blank"
              rel="noreferrer"
              className="text-[10px] text-amber-400 hover:text-amber-300 underline"
            >
              v{updateInfo.latest} available ↗
            </a>
          )}
          {updateInfo?.error && (
            <span className="text-[10px] text-red-400">{updateInfo.error}</span>
          )}
        </div>

        {/* Actions */}
        <button
          className="px-2 py-1 rounded text-xs bg-slate-700 border border-slate-600 text-slate-300 hover:bg-slate-600 transition-colors"
          onClick={handleLoadNew}
        >
          Load New
        </button>
        <button
          className={`px-2 py-1 rounded text-xs font-semibold border transition-colors ${hasChanges ? 'bg-blue-700 border-blue-600 text-white hover:bg-blue-600' : 'bg-slate-800 border-slate-700 text-slate-500 cursor-not-allowed'}`}
          onClick={() => handleDownload()}
          disabled={!hasChanges}
        >
          Download Save
        </button>
      </header>

      {/* Vault dedup notice: Pokémon that were still in this save (an earlier
          deposit was never downloaded) get removed from the Vault on load. */}
      {vaultNotice.length > 0 && (
        <div className="flex items-center gap-2 px-4 py-1.5 bg-amber-900/40 border-b border-amber-700/50 text-amber-200 text-xs flex-none">
          <span className="font-semibold">Vault synced:</span>
          <span className="text-amber-100/90">
            {vaultNotice.length} Pokémon already in this save ({vaultNotice.filter(Boolean).join(', ')}) {vaultNotice.length === 1 ? 'was' : 'were'} removed from the Vault to avoid duplicates.
          </span>
          <button
            className="ml-auto px-2 py-0.5 rounded bg-amber-800/60 hover:bg-amber-700/60 text-amber-100"
            onClick={() => setVaultNotice([])}
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Proactive vault-loss detection: this save exactly matches an earlier
          output whose vault held Pokémon now missing from both the vault and this
          save (e.g. a withdraw that was never downloaded). Offer to restore. */}
      {vaultLost.length > 0 && (
        <div className="flex items-center gap-2 px-4 py-1.5 bg-rose-900/40 border-b border-rose-700/50 text-rose-100 text-xs flex-none">
          <span className="font-semibold">Missing from Vault:</span>
          <span className="text-rose-100/90">
            {vaultLost.length} Pokémon ({vaultLost.filter(Boolean).join(', ')}) {vaultLost.length === 1 ? 'was' : 'were'} in your Vault when this save was made but {vaultLost.length === 1 ? 'is' : 'are'} now gone. Restore {vaultLost.length === 1 ? 'it' : 'them'} to the Vault?
          </span>
          <button
            className="ml-auto px-2 py-0.5 rounded bg-rose-600 hover:bg-rose-500 text-white font-semibold"
            onClick={handleRecoverLost}
          >
            Restore
          </button>
          <button
            className="px-2 py-0.5 rounded bg-rose-800/60 hover:bg-rose-700/60 text-rose-100"
            onClick={() => setVaultLost([])}
            title="Dismiss if you released them on purpose"
          >
            Dismiss
          </button>
        </div>
      )}
      {vaultRecovered && vaultRecovered.length > 0 && (
        <div className="flex items-center gap-2 px-4 py-1.5 bg-emerald-900/40 border-b border-emerald-700/50 text-emerald-100 text-xs flex-none">
          <span className="font-semibold">Vault restored:</span>
          <span className="text-emerald-100/90">{vaultRecovered.filter(Boolean).join(', ')} returned to the Vault.</span>
          <button
            className="ml-auto px-2 py-0.5 rounded bg-emerald-800/60 hover:bg-emerald-700/60 text-emerald-100"
            onClick={() => setVaultRecovered(null)}
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Content */}
      <main className="flex flex-1 min-h-0 overflow-hidden">
        {activeTab === 'bank'     && <BankView  save={saveData} onSaveUpdate={handleSaveUpdate} hasPortaPc={hasPortaPc} focus={bankFocus} />}
        {activeTab === 'dex'      && <DexView />}
        {activeTab === 'vault'    && <VaultView save={saveData} onSaveUpdate={handleSaveUpdate} focus={vaultFocus} />}
        {activeTab === 'trade'    && <TradeView save={saveData} onSaveUpdate={handleSaveUpdate} />}
        {activeTab === 'items'    && <ItemsView />}
        {activeTab === 'builder'  && <BuilderView />}
        {activeTab === 'settings' && <SettingsView />}
      </main>

      {searchOpen && <SearchOverlay onClose={() => setSearchOpen(false)} onJump={handleJump} />}
      {timeMachineOpen && (
        <TimeMachineModal
          onClose={() => setTimeMachineOpen(false)}
          onRestore={file => { setTimeMachineOpen(false); handleRestoreBackup(file) }}
        />
      )}
      {integrityReport && (
        <IntegrityReportModal
          message={integrityReport.message}
          report={integrityReport.report}
          onDownloadAnyway={() => handleDownload(true)}
          onClose={() => setIntegrityReport(null)}
        />
      )}
    </div>
  )
}

function TrainerStat({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex flex-col items-center">
      <span className="text-[9px] text-slate-500 uppercase tracking-wider">{label}</span>
      <span className="text-xs text-slate-200 font-medium">{value}</span>
    </div>
  )
}
