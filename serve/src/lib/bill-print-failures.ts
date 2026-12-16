import { useSyncExternalStore } from 'react'

/**
 * Bill prints that failed and have not been printed since, keyed by table (or the
 * invoice for tableless orders). Persisted so the error icon on the table card
 * survives a reload; cleared when the same bill later prints.
 */
export interface BillPrintFailure {
  invoice: string
  table: string | null
  reason: string
  at: number
}

const STORAGE_KEY = 'ury-serve:bill-print-failures'

function read(): Record<string, BillPrintFailure> {
  try {
    return JSON.parse(localStorage.getItem(STORAGE_KEY) ?? '{}') as Record<string, BillPrintFailure>
  } catch {
    return {}
  }
}

let snapshot = read()
const listeners = new Set<() => void>()

function commit(next: Record<string, BillPrintFailure>) {
  snapshot = next
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(next))
  } catch {
    // Storage full or unavailable: keep the in-memory copy.
  }
  listeners.forEach((fn) => fn())
}

const keyOf = (table: string | null | undefined, invoice: string) => table || invoice

export function recordBillPrintFailure(failure: Omit<BillPrintFailure, 'at'>) {
  commit({ ...snapshot, [keyOf(failure.table, failure.invoice)]: { ...failure, at: Date.now() } })
}

export function clearBillPrintFailure(table: string | null | undefined, invoice: string) {
  const key = keyOf(table, invoice)
  const next = Object.fromEntries(
    Object.entries(snapshot).filter(([k, v]) => k !== key && v.invoice !== invoice)
  )
  if (Object.keys(next).length !== Object.keys(snapshot).length) commit(next)
}

export function useBillPrintFailures(): Record<string, BillPrintFailure> {
  return useSyncExternalStore(
    (fn) => {
      listeners.add(fn)
      return () => listeners.delete(fn)
    },
    () => snapshot
  )
}
