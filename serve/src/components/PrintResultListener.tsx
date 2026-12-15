import { useEffect } from 'react'
import { showToast } from '@ury/ui'
import {
  subscribeInvoicePrintResult,
  type InvoicePrintCompleted,
  type InvoicePrintFailed,
} from '@ury/core'
import { BILL_PRINT_RESULT_EVENT, type BillPrintResultDetail } from '../lib/bill-print-events'

/** Failure toasts stay up long enough to be read on a busy floor. */
const FAILED_TOAST_MS = 10000

export function billPrintFailedMessage(payload: InvoicePrintFailed): string {
  const reason = payload.reason ? ` (${payload.reason})` : ''
  return `Bill for ${payload.invoice} did not print${reason}. The table stays occupied. Reprint the bill.`
}

function announce(detail: BillPrintResultDetail) {
  window.dispatchEvent(new CustomEvent<BillPrintResultDetail>(BILL_PRINT_RESULT_EVENT, { detail }))
}

/**
 * Reports how network (CUPS) bill print jobs end.
 *
 * - Failed / cancelled: error toast. The server sends this event only to the user who printed.
 * - Completed: no toast (it arrives a second or two after "Bill sent to printer");
 *   an open Order page refreshes through BILL_PRINT_RESULT_EVENT.
 */
export default function PrintResultListener() {
  useEffect(() => {
    const onCompleted = (payload: InvoicePrintCompleted) => {
      if (!payload?.invoice) return
      announce({ invoice: payload.invoice, status: 'completed' })
    }
    const onFailed = (payload: InvoicePrintFailed) => {
      if (!payload?.invoice) return
      showToast.error(billPrintFailedMessage(payload), { autoClose: FAILED_TOAST_MS })
      announce({ invoice: payload.invoice, status: 'failed' })
    }
    return subscribeInvoicePrintResult(onCompleted, onFailed)
  }, [])

  return null
}
