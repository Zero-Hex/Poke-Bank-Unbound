// Promise-based confirm dialog to replace blocking window.confirm. A single
// <ConfirmHost/> subscribes; `confirmDialog(...)` returns a Promise<boolean> that
// resolves when the user chooses. Falls back to window.confirm if no host mounted.

export interface ConfirmOptions {
  title?: string
  confirmLabel?: string
  cancelLabel?: string
  danger?: boolean
}

export interface ConfirmRequest {
  message: string
  opts: ConfirmOptions
  resolve: (ok: boolean) => void
}

let listener: ((req: ConfirmRequest | null) => void) | null = null

export function subscribeConfirm(l: (req: ConfirmRequest | null) => void): () => void {
  listener = l
  return () => { if (listener === l) listener = null }
}

export function confirmDialog(message: string, opts: ConfirmOptions = {}): Promise<boolean> {
  return new Promise(resolve => {
    if (!listener) { resolve(window.confirm(message)); return }
    listener({ message, opts, resolve })
  })
}
