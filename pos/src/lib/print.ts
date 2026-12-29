import { printWithQz } from '@ury/core';
import { t } from '../i18n';
import {
  getBillPrintCopies,
  getInvoicePrintHtml,
  networkPrint,
  selectNetworkPrinter,
  updatePrintStatus
} from './invoice-api';
import { PosProfileCombined } from './pos-profile-api';

interface PrintOrderParams {
  orderId: string;
  posProfile: PosProfileCombined;
  printFormat?: string | null;
  /** Window from `openPrintWindow`, opened on the click before any await. */
  printWindow?: Window | null;
}

export class PrintBlockedError extends Error {
  constructor(message: string = t('errors.print_blocked')) {
    super(message);
    this.name = 'PrintBlockedError';
  }
}

/**
 * Call synchronously in the click handler: browsers block a window opened after
 * an await. Returns null when blocked, or when the profile prints without one.
 */
export function openPrintWindow(posProfile?: Pick<PosProfileCombined, 'print_type'>): Window | null {
  if (posProfile?.print_type === 'qz' || posProfile?.print_type === 'network') return null;
  // No 'noopener' here: it makes window.open return null even on success.
  const printWindow = window.open('', '_blank');
  if (printWindow) printWindow.opener = null;
  return printWindow;
}

export async function printOrder({ orderId, posProfile, printFormat, printWindow }: PrintOrderParams): Promise<'qz' | 'network' | 'socket'> {
  const { print_type, qz_host, print_format, printer, name, cashier, multiple_cashier } = posProfile;
  const format = printFormat || print_format || '';
  if (print_type === 'qz' || print_type === 'network') printWindow?.close();

  if (print_type === 'qz') {
    if (!qz_host) {
      throw new Error('QZ host is not set');
    }
    const [html, copies] = await Promise.all([getInvoicePrintHtml(orderId, format as string), getBillPrintCopies(orderId)]);
    await printWithQz(qz_host, html, { copies });
    await updatePrintStatus(orderId);
    return 'qz';
  } else if (print_type === 'network') {
    if (cashier && !multiple_cashier) {
      await networkPrint(orderId, printer as string, format as string);
    } else {
      await selectNetworkPrinter(orderId, name, format);
    }
    await updatePrintStatus(orderId);
    return 'network';
  } else {
    // Redirect to printview page
    const formatParam = format ? `&format=${encodeURIComponent(format)}` : '';
    const url = `/printview?doctype=POS Invoice&name=${orderId}${formatParam}&no_letterhead=1&settings={}&letterhead=No Letterhead&trigger_print=1&_lang=en`;
    const target = printWindow === undefined ? openPrintWindow() : printWindow;
    if (!target || target.closed) {
      throw new PrintBlockedError();
    }
    target.location.href = url;
    await updatePrintStatus(orderId);
    return 'socket';
  }
}