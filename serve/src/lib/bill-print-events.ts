/**
 * Window event fired by PrintResultListener when a network (CUPS) bill print job
 * ends, so an open Order page can refresh. Kept out of lib/print so tests that
 * mock lib/print do not have to know about it.
 */
export const BILL_PRINT_RESULT_EVENT = 'ury-serve:bill-print-result'

export interface BillPrintResultDetail {
  invoice: string
  table?: string | null
  status: 'completed' | 'failed'
}
