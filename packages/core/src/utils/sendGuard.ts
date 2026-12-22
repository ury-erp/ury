/**
 * Guards one order send against a second tap and a retry after a lost response.
 *
 * `tryAcquire` is synchronous. React state (`submitting`) only changes on the
 * next render, so a second tap that lands before that render, or while the
 * first send is still waiting on network calls, would pass a state check.
 * A plain object field changes immediately and refuses it.
 *
 * `requestIdFor` returns the same id for an identical payload until `settle`
 * is called. A send that never got its answer (slow or dropped connection) can
 * then be repeated with the same id, and the server returns the first result
 * instead of creating a second invoice.
 */
export interface SendGuard {
  /** Take the guard. Returns false when a send is already running. */
  tryAcquire(): boolean
  /** Give the guard back once the send has finished, whatever the outcome. */
  release(): void
  /** Id for this payload; unchanged for an identical payload until `settle`. */
  requestIdFor(payload: unknown): string
  /** The server answered (success or rejection): the next send gets a new id. */
  settle(): void
}

function newRequestId(): string {
  const webCrypto = typeof crypto !== 'undefined' ? crypto : undefined
  if (webCrypto && typeof webCrypto.randomUUID === 'function') {
    return webCrypto.randomUUID()
  }
  // randomUUID needs a secure context; fall back for plain-http LAN installs.
  const bytes = new Uint8Array(16)
  if (webCrypto && typeof webCrypto.getRandomValues === 'function') {
    webCrypto.getRandomValues(bytes)
  } else {
    for (let i = 0; i < bytes.length; i += 1) bytes[i] = Math.floor(Math.random() * 256)
  }
  return Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('')
}

export function createSendGuard(): SendGuard {
  let busy = false
  let current: { key: string; id: string } | null = null

  return {
    tryAcquire() {
      if (busy) return false
      busy = true
      return true
    },
    release() {
      busy = false
    },
    requestIdFor(payload) {
      const key = JSON.stringify(payload)
      if (!current || current.key !== key) {
        current = { key, id: newRequestId() }
      }
      return current.id
    },
    settle() {
      current = null
    },
  }
}

/**
 * True when the server ran the send and answered with an error, so it saved
 * nothing and the next send is a new request.
 *
 * frappe-js-sdk reports a dropped connection or a timeout as `httpStatus: 0`,
 * and a proxy that gave up waiting (502/503/504) answers before the server
 * finished: in those cases the send may still have landed, so they are not
 * answers and the retry must keep its request id.
 */
export function isServerAnswer(error: unknown): boolean {
  if (!error || typeof error !== 'object') return false
  const status = (error as { httpStatus?: unknown }).httpStatus
  if (typeof status !== 'number') return false
  return (status >= 400 && status < 500) || status === 500
}
