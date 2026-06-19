import type { ReactNode } from 'react'

// The amber multi-select strip shared by Bank and Vault: instruction text on
// the left, view-specific action buttons (children), and a cancel "×".
export function SelectionBar({
  instruction,
  onCancel,
  children,
}: {
  instruction: string
  onCancel: () => void
  children: ReactNode
}) {
  return (
    <div className="flex items-center gap-3 px-4 py-2 bg-amber-950 border-b border-amber-800 flex-none">
      <span className="text-amber-200 text-xs font-medium flex-1">{instruction}</span>
      {children}
      <button
        className="text-amber-400 hover:text-white text-lg leading-none px-1"
        onClick={onCancel}
        title="Cancel"
      >
        ×
      </button>
    </div>
  )
}
