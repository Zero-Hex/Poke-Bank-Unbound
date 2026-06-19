// Tiny dependency-free toast store. A module-level event source so any code
// (even outside the React tree) can raise a toast via `toast(...)`, and the
// single <Toaster/> subscribes to render them. Replaces blocking window.alert.

export type ToastType = 'info' | 'success' | 'warning' | 'error'
export interface Toast { id: number; message: string; type: ToastType }

let toasts: Toast[] = []
let nextId = 1
const listeners = new Set<(t: Toast[]) => void>()

function emit() {
  const snapshot = [...toasts]
  listeners.forEach(l => l(snapshot))
}

export function subscribe(l: (t: Toast[]) => void): () => void {
  listeners.add(l)
  l([...toasts])
  return () => { listeners.delete(l) }
}

export function dismissToast(id: number) {
  toasts = toasts.filter(t => t.id !== id)
  emit()
}

// Default durations lean longer for errors so the user can read them.
const DEFAULT_MS: Record<ToastType, number> = { info: 4000, success: 3000, warning: 5000, error: 7000 }

export function toast(message: string, type: ToastType = 'info', ms?: number): number {
  const id = nextId++
  toasts = [...toasts, { id, message, type }]
  emit()
  const dur = ms ?? DEFAULT_MS[type]
  if (dur > 0) setTimeout(() => dismissToast(id), dur)
  return id
}

export const toastError = (message: string) => toast(message, 'error')
export const toastSuccess = (message: string) => toast(message, 'success')
export const toastWarning = (message: string) => toast(message, 'warning')
