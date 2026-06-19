import { useEffect, useState } from 'react'
import { subscribeConfirm, type ConfirmRequest } from '../lib/confirm'

export function ConfirmHost() {
  const [req, setReq] = useState<ConfirmRequest | null>(null)
  useEffect(() => subscribeConfirm(setReq), [])

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (!req) return
      if (e.key === 'Escape') answer(false)
      if (e.key === 'Enter') answer(true)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  })

  function answer(ok: boolean) {
    if (!req) return
    req.resolve(ok)
    setReq(null)
  }

  if (!req) return null
  const { message, opts } = req
  return (
    <div className="fixed inset-0 z-[98] bg-black/50 flex items-center justify-center p-4" onClick={() => answer(false)}>
      <div className="w-96 max-w-full bg-slate-900 border border-slate-700 rounded-xl shadow-2xl p-4" onClick={e => e.stopPropagation()}>
        {opts.title && <div className="text-white font-semibold text-sm mb-1">{opts.title}</div>}
        <div className="text-slate-300 text-sm whitespace-pre-line">{message}</div>
        <div className="flex justify-end gap-2 mt-4">
          <button
            className="px-3 py-1.5 rounded text-xs bg-slate-700 hover:bg-slate-600 text-slate-200 border border-slate-600"
            onClick={() => answer(false)}
          >
            {opts.cancelLabel || 'Cancel'}
          </button>
          <button
            autoFocus
            className={`px-3 py-1.5 rounded text-xs font-semibold text-white ${
              opts.danger ? 'bg-rose-700 hover:bg-rose-600' : 'bg-blue-700 hover:bg-blue-600'
            }`}
            onClick={() => answer(true)}
          >
            {opts.confirmLabel || 'Confirm'}
          </button>
        </div>
      </div>
    </div>
  )
}
