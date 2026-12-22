import { printWithQz } from '@ury/core'
import {
  assertNetworkPrintSuccess,
  getBillPrintCopies,
  getInvoicePrintHtml,
  networkPrint,
  printPosPage,
  selectNetworkPrinter,
  updatePrintStatus,
} from './invoice-api'
import { PosProfileCombined } from './pos-profile-api'

interface PrintOrderParams {
  orderId: string
  posProfile: PosProfileCombined
  printFormat?: string | null
}

export async function printOrder({
  orderId,
  posProfile,
  printFormat,
}: PrintOrderParams): Promise<'qz' | 'network' | 'socket'> {
  const { print_type, qz_host, print_format, printer, name, cashier, multiple_cashier } =
    posProfile
  const format = printFormat || print_format

  if (print_type === 'qz') {
    if (!qz_host) {
      throw new Error('QZ host is not set')
    }
    if (!format) {
      throw new Error('Print format is not set')
    }
    const [html, copies] = await Promise.all([
      getInvoicePrintHtml(orderId, format as string),
      getBillPrintCopies(orderId),
    ])
    try {
      await printWithQz(qz_host, html, { copies })
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error)
      if (/sign|init|uninitialized|private key|key/i.test(message)) {
        throw new Error(
          'QZ printing is not configured. Set VITE_QZ_SIGN_KEY or provide serve/privateKey.ts, then rebuild.'
        )
      }
      throw error
    }
    await updatePrintStatus(orderId)
    return 'qz'
  }

  if (print_type === 'network') {
    if (!format) {
      throw new Error('Print format is not set')
    }
    const result =
      cashier && !multiple_cashier
        ? await networkPrint(orderId, printer as string, format as string)
        : await selectNetworkPrinter(orderId, name, format)
    assertNetworkPrintSuccess(result)
    // Success here only means CUPS accepted the bill job. The server marks the bill
    // printed and frees the table later, when CUPS reports the job COMPLETED
    // (ury/ury/printing/finalizer.py). PrintResultListener reports a failed job.
    return 'network'
  }

  // Socket / desk print station — realtime channel print_{branch}
  if (!format) {
    throw new Error('Print format is not set')
  }
  await printPosPage(orderId, format as string)
  return 'socket'
}
