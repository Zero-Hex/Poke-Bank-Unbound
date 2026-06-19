import { useEffect, useState } from 'react'
import { subscribe, dismissToast, type Toast, type ToastType } from '../lib/toast'

const STYLES: Record<ToastType, string> = {
  info:    'bg-slate-800 border-slate-600 text-slate-100',
  success: 'bg-emerald-900/90 border-emerald-600 text-emerald-100',
  warning: 'bg-amber-900/90 border-amber-600 text-amber-100',
  error:   'bg-rose-900/90 border-rose-600 text-rose-100',
}

const ICON: Record<ToastType, string> = { info: 'ℹ', success: '✓', warning: '⚠', error: '✕' }

export function Toaster() {
  const [items, setItems] = useState<Toast[]>([])
  useEffect(() => subscribe(setItems), [])

  if (items.length === 0) return null
  return (
    <div className="fixed bottom-4 right-4 z-[100] flex flex-col gap-2 w-80 max-w-[calc(100vw-2rem)] pointer-events-none">
      {items.map(t => (
        <div
          key={t.id}
          className={`pointer-events-auto flex items-start gap-2 px-3 py-2 rounded-lg border shadow-xl text-xs cursor-pointer animate-[fadeIn_0.15s_ease-out] ${STYLES[t.type]}`}
          onClick={() => dismissToast(t.id)}
          role="status"
          title="Dismiss"
        >
          <span className="flex-none font-bold leading-5">{ICON[t.type]}</span>
          <span className="flex-1 whitespace-pre-line leading-5">{t.message}</span>
          <span className="flex-none text-white/40 hover:text-white/80 leading-5">×</span>
        </div>
      ))}
    </div>
  )
}
