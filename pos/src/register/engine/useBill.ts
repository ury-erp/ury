import { create } from 'zustand';
import { getCombinedOrderTotals, isMergedBill } from '../../lib/invoice-api';
import { fetchInvoiceByName } from '../../lib/order-api';
import { isCartDirty, usePOSStore } from '../../store/pos-store';
import { useRootStore } from '../../store/root-store';
import { canBill } from './billing-role';
import { linesToSend } from './gaps/fire-later';

// The server keeps `invoice_printed` set after a printed bill is edited, so the
// till remembers which bills must be printed again. Device-local.
const REPRINT_KEY = 'ury_pos_reprint_required';

const readReprint = (): string[] => {
  try {
    return JSON.parse(localStorage.getItem(REPRINT_KEY) || '[]');
  } catch {
    return [];
  }
};

const useReprint = create<{ names: string[] }>(() => ({ names: readReprint() }));

const writeReprint = (names: string[]) => {
  useReprint.setState({ names });
  try {
    localStorage.setItem(REPRINT_KEY, JSON.stringify(names.slice(-100)));
  } catch {
    // Storage full or blocked: the in-memory list still applies.
  }
};

export const isReprintRequired = (name: string): boolean => useReprint.getState().names.includes(name);

export const requireReprint = (name: string): void => {
  if (!isReprintRequired(name)) writeReprint([...useReprint.getState().names, name]);
};

/** Call after the bill was printed successfully. */
export const markBillPrinted = (name: string): void => {
  // The server clears its mark on print; drop ours so no refetch is needed.
  const saved = usePOSStore.getState().savedInvoice;
  if (saved?.name === name && saved.changedAfterPrint) {
    usePOSStore.setState({ savedInvoice: { ...saved, changedAfterPrint: false } });
  }
  if (isReprintRequired(name)) writeReprint(useReprint.getState().names.filter(n => n !== name));
};

export type BillOpenResult = 'ok' | 'dirty' | 'failed';
/** Why pay is unavailable. */
export type PayBlock = 'unsaved' | 'dirty' | 'empty' | 'not_draft' | 'role' | 'later';

// Only the latest openBill may load, so a slow one cannot replace a newer bill.
let openRequest = 0;

/** Starts an empty order. Refuses unsent changes unless `discard` is set, and any during a payment. */
export function newBill({ discard = false }: { discard?: boolean } = {}): 'ok' | 'dirty' | 'paying' {
  if (usePOSStore.getState().isPaying) return 'paying';
  if (!discard && isCartDirty(usePOSStore.getState())) return 'dirty';
  openRequest++;
  usePOSStore.getState().resetOrderState();
  return 'ok';
}

/** Loads a saved invoice by name. Refuses unsent changes unless `discard` is set. */
async function openBill(name: string, { discard = false }: { discard?: boolean } = {}): Promise<BillOpenResult> {
  const before = usePOSStore.getState();
  // The bill being paid stays on screen until the payment is over.
  if (before.isPaying) return 'failed';
  if (!discard && isCartDirty(before)) return 'dirty';
  const request = ++openRequest;
  try {
    const doc = await fetchInvoiceByName(name);
    if (request !== openRequest || !doc?.name) return 'failed';
    const now = usePOSStore.getState();
    if (now.isPaying) return 'failed';
    // Lines added while the bill was loading must not be overwritten.
    if (now.activeOrders !== before.activeOrders && isCartDirty(now)) return 'dirty';
    now.cancelTableLoad?.();
    now.loadSavedInvoice(doc);
    return 'ok';
  } catch (error) {
    console.error('Failed to open bill:', error);
    return 'failed';
  }
}

export function useBill() {
  const state = usePOSStore();
  const user = useRootStore(root => root.user);
  const reprintNames = useReprint(s => s.names);
  const { savedInvoice: invoice, activeOrders: items, posProfile } = state;

  const isSaved = invoice !== null;
  const isDirty = isCartDirty(state);
  const itemCount = items.reduce((sum, item) => sum + item.quantity, 0);

  // Server totals apply only while the cart is exactly what the server has.
  const isEstimate = !invoice || isDirty;
  let subtotal: number;
  let taxes = 0;
  let total: number;
  if (!isEstimate) {
    subtotal = invoice.netTotal;
    taxes = invoice.totalTaxes;
    total = posProfile?.disable_rounded_total ? invoice.grandTotal : invoice.roundedTotal || invoice.grandTotal;
    if (isMergedBill({ custom_merged_pos_invoice: invoice.mergedInvoice })) {
      total = getCombinedOrderTotals({
        rounded_total: invoice.roundedTotal,
        grand_total: invoice.grandTotal,
        custom_merged_total: invoice.mergedTotal,
      }).roundedTotal;
    }
  } else {
    subtotal = linesToSend(items).reduce((sum, item) => sum + state.getItemPrice(item) * item.quantity, 0);
    total = subtotal;
  }

  const mayBill = canBill(posProfile, user?.roles, user?.name);

  const payBlocked: PayBlock | null = !invoice
    ? 'unsaved'
    : isDirty
      ? 'dirty'
      : invoice.docstatus !== 0
        ? 'not_draft'
        : items.length === 0
          ? 'empty'
          : linesToSend(items).length < items.length
            ? 'later'
            : !mayBill
            ? 'role'
            : null;

  const printRequired = !(
    Number(posProfile?.enable_payment_without_printing) === 1 ||
    Number(posProfile?.custom_enable_payment_without_printing) === 1
  );
  const needsPrint = printRequired && invoice !== null
    && (!invoice.printed || Boolean(invoice.changedAfterPrint) || reprintNames.includes(invoice.name));

  return {
    invoice,
    isSaved,
    isDirty,
    items,
    itemCount,
    subtotal,
    taxes,
    total,
    isEstimate,
    canPay: payBlocked === null,
    payBlocked,
    needsPrint,
    printRequired,
    newBill,
    openBill,
  };
}
