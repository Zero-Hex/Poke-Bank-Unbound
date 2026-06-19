// Shared "move selected Pokémon to a box" picker, used by Bank (→ PC box) and
// Vault (→ PC box / → vault box). Presentation only: callers pass the target
// list with free counts already computed (so each keeps its own slot math).

export interface MoveTarget {
  box: number
  label: string
  free: number
  enough: boolean
}

export function MoveToBoxModal({
  title,
  targets,
  onPick,
  onCancel,
}: {
  title: string
  targets: MoveTarget[]
  onPick: (box: number) => void
  onCancel: () => void
}) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60" onClick={onCancel}>
      <div className="bg-slate-800 rounded-lg p-4 w-80 max-h-[70vh] flex flex-col" onClick={e => e.stopPropagation()}>
        <div className="text-white font-semibold text-sm mb-1">{title}</div>
        <div className="text-slate-500 text-[10px] mb-2">Grayed boxes don't have enough free slots</div>
        <div className="overflow-auto flex-1">
          {targets.map(t => (
            <button
              key={t.box}
              disabled={!t.enough}
              className={`w-full flex items-center justify-between px-3 py-1.5 text-xs rounded transition-colors mb-0.5
                ${t.enough ? 'text-slate-300 hover:bg-slate-700 hover:text-white cursor-pointer' : 'text-slate-600 cursor-not-allowed'}
              `}
              onClick={() => t.enough && onPick(t.box)}
            >
              <span>{t.label}</span>
              <span className={`text-[10px] ${t.enough ? 'text-emerald-400' : 'text-slate-600'}`}>{t.free} free</span>
            </button>
          ))}
        </div>
        <button className="mt-3 px-3 py-1 text-xs bg-slate-600 hover:bg-slate-500 text-white rounded" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </div>
  )
}
