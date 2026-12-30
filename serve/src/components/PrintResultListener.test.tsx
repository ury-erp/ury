import { render } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const { subscribeInvoicePrintResult, subscribeKotPrintFailed, unsubscribe, showToastError, showToastSuccess } = vi.hoisted(() => ({
  subscribeInvoicePrintResult: vi.fn(),
  subscribeKotPrintFailed: vi.fn(),
  unsubscribe: vi.fn(),
  showToastError: vi.fn(),
  showToastSuccess: vi.fn(),
}))

vi.mock('@ury/core', () => ({ subscribeInvoicePrintResult, subscribeKotPrintFailed }))
vi.mock('@ury/ui', () => ({ showToast: { error: showToastError, success: showToastSuccess } }))

import PrintResultListener, { billPrintFailedMessage } from './PrintResultListener'
import { BILL_PRINT_RESULT_EVENT } from '../lib/bill-print-events'

type Handler = (payload: Record<string, unknown>) => void

function mountListener() {
  const view = render(<PrintResultListener />)
  const [onCompleted, onFailed] = subscribeInvoicePrintResult.mock.calls[0] as [Handler, Handler]
  return { view, onCompleted, onFailed }
}

describe('PrintResultListener', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    subscribeInvoicePrintResult.mockReturnValue(unsubscribe)
  })

  it('shows one long error toast when a bill print fails and tells the open order', () => {
    const events: unknown[] = []
    const record = (e: Event) => events.push((e as CustomEvent).detail)
    window.addEventListener(BILL_PRINT_RESULT_EVENT, record)
    const { onFailed } = mountListener()

    onFailed({ invoice: 'INV-1', reason: 'processing-to-stop-point' })

    expect(showToastError).toHaveBeenCalledTimes(1)
    expect(showToastError).toHaveBeenCalledWith(
      'Bill for INV-1 did not print (processing-to-stop-point). The table stays occupied. Reprint the bill.',
      { autoClose: 10000 }
    )
    expect(events).toEqual([{ invoice: 'INV-1', table: undefined, status: 'failed' }])
    window.removeEventListener(BILL_PRINT_RESULT_EVENT, record)
  })

  it('shows a success toast naming the table when a bill print completes', () => {
    const events: unknown[] = []
    const record = (e: Event) => events.push((e as CustomEvent).detail)
    window.addEventListener(BILL_PRINT_RESULT_EVENT, record)
    const { onCompleted } = mountListener()

    onCompleted({ invoice: 'INV-1', restaurant_table: 'F1', print_job_id: 'cashier-1' })

    expect(showToastSuccess).toHaveBeenCalledWith('Bill printed for table F1')
    expect(showToastError).not.toHaveBeenCalled()
    expect(events).toEqual([{ invoice: 'INV-1', table: 'F1', status: 'completed' }])
    window.removeEventListener(BILL_PRINT_RESULT_EVENT, record)
  })

  it('ignores events without an invoice and unsubscribes on unmount', () => {
    const { view, onFailed } = mountListener()
    onFailed({})
    expect(showToastError).not.toHaveBeenCalled()

    view.unmount()
    expect(unsubscribe).toHaveBeenCalledTimes(1)
  })

  it('tells the user when a kitchen ticket did not print', () => {
    mountListener()
    const [onKotFailed] = subscribeKotPrintFailed.mock.calls[0] as [Handler]

    onKotFailed({ message: 'Kitchen ticket for table F1 did not print.' })

    expect(showToastError).toHaveBeenCalledWith('Kitchen ticket for table F1 did not print.', { autoClose: 10000 })
  })

  it('omits the reason when the server sends none', () => {
    expect(billPrintFailedMessage({ invoice: 'INV-2', reason: null })).toBe(
      'Bill for INV-2 did not print. The table stays occupied. Reprint the bill.'
    )
  })
})
