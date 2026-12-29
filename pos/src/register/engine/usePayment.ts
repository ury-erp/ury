import { useEffect, useRef, useState } from 'react';
import { call, formatCurrency, parseFrappeError } from '@ury/core';
import { showToast } from '@ury/ui';
import { DEFAULT_PAYMENT_MODE } from '../../data/order-types';
import { t } from '../../i18n';
import { getCombinedOrderTotals, isMergedBill, resolvePrintFormat } from '../../lib/invoice-api';
import { fetchInvoiceByName, type POSInvoice } from '../../lib/order-api';
import { openCashDrawer, openPrintWindow, PrintBlockedError, printOrder } from '../../lib/print';
import { previewBillDiscount, type DiscountPreview } from '../../lib/register-api';
import { isCartDirty, usePOSStore } from '../../store/pos-store';
import { useRootStore } from '../../store/root-store';
import { canBill } from './billing-role';
import { useFireLater } from './gaps/fire-later';
import { isReprintRequired, markBillPrinted } from './useBill';
import type { PayTarget, SavedInvoice } from './types';

const MAKE_INVOICE = 'ury.ury.doctype.ury_order.ury_order.make_invoice';
const SUBMIT_INVOICE = 'ury.ury.doctype.ury_order.ury_order.submit_order_invoice';
const CASH_STEPS = [5, 10, 20, 50, 100, 500, 1000];

// Bills being paid right now, shared so no second caller or tap can pay the same one.
const inFlight = new Set<string>();

export type DiscountType = 'percentage' | 'amount';
export type PaymentBlock = 'role' | 'dirty' | 'not_draft' | 'later' | 'over_tender';

export interface PaymentOptions {
  /** Default to the POS Profile's name and cashier. */
  posProfile?: string;
  cashier?: string;
  owner?: string;
  /** Sent as `loyalty_points` when above 0. */
  loyaltyPoints?: number;
  /** Value of those points; the server counts it as paid, so it is not collected. */
  loyaltyAmount?: number;
  onPaid?: (result: { invoice: string; change: number }) => void | Promise<void>;
  /** `invoice` is the bill as the server has it now, or null when it could not be read. */
  onFailed?: (result: { error: string; invoice: POSInvoice | null }) => void;
}

/** `changedAfterPrint` is the server's `custom_bill_changed_after_print`. */
export type PaymentTarget = PayTarget & { changedAfterPrint?: boolean };

/** The pay target of the bill in the cart, with the combined total for a merged bill. */
export function payTargetFromSaved(saved: SavedInvoice, tableLabel?: string | null): PaymentTarget {
  const merged = isMergedBill({ custom_merged_pos_invoice: saved.mergedInvoice });
  const combined = merged
    ? getCombinedOrderTotals({
        rounded_total: saved.roundedTotal,
        grand_total: saved.grandTotal,
        custom_merged_total: saved.mergedTotal,
      })
    : null;
  return {
    invoice: saved.name,
    customer: saved.customer,
    table: saved.table,
    tableLabel: tableLabel ?? saved.table,
    grandTotal: combined?.grandTotal ?? saved.grandTotal,
    roundedTotal: combined?.roundedTotal ?? saved.roundedTotal,
    discountPercentage: saved.discountPercentage,
    discountAmount: saved.discountAmount,
    printed: saved.printed,
    changedAfterPrint: saved.changedAfterPrint,
    mergedInvoice: saved.mergedInvoice,
  };
}

/** The exact amount, then the next larger round figures a customer is likely to hand over. */
export function quickCashAmounts(amount: number, count = 4): number[] {
  if (!(amount > 0)) return [];
  const roundUps = CASH_STEPS.map(step => Math.ceil(amount / step) * step).filter(value => value > amount);
  return [amount, ...Array.from(new Set(roundUps)).sort((a, b) => a - b).slice(0, count)];
}

const round2 = (value: number) => Math.round(value * 100) / 100;

export function usePayment(target: PaymentTarget, options: PaymentOptions = {}) {
  const store = usePOSStore();
  const user = useRootStore(root => root.user);
  const { paymentModes, fetchPaymentModes, posProfile, currencySymbol } = store;

  const canTogglePrint = Boolean(
    Number(posProfile?.enable_payment_without_printing) === 1 ||
    Number(posProfile?.custom_enable_payment_without_printing) === 1
  );
  const merged = Boolean(target.mergedInvoice);

  // Reopened orders keep their discount type: percentage wins, otherwise a fixed amount
  const [discountType, setType] = useState<DiscountType>(
    !target.discountPercentage && target.discountAmount && target.discountAmount > 0 ? 'amount' : 'percentage'
  );
  const initialValue = target.discountPercentage
    ? String(target.discountPercentage)
    : (target.discountAmount && target.discountAmount > 0 ? String(target.discountAmount) : '');
  const [discountValue, setValue] = useState(merged ? '' : initialValue);
  // Only what was applied is sent to the server, so the payment matches the total shown
  const [appliedValue, setAppliedValue] = useState<number | null>(
    !merged && initialValue ? parseFloat(initialValue) : null
  );
  const sentDiscount = merged ? null : appliedValue;
  // Server totals for a discount that is not saved on the bill yet.
  const [preview, setPreview] = useState<{ type: DiscountType; value: number; totals: DiscountPreview } | null>(null);
  const [isPreviewing, setPreviewing] = useState(false);
  const previewRequest = useRef(0);
  const previewingValue = useRef(0);

  const [printInvoice, setPrintInvoice] = useState(canTogglePrint);
  const [isProcessing, setIsProcessing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [settled, setSettled] = useState(false);
  // What was on the bill when this screen last printed it.
  const [printedAs, setPrintedAs] = useState<string | null>(null);
  const [paymentInputs, setPaymentInputs] = useState<{ [mode: string]: string }>({});
  // The mode `payWith` put the whole amount on; it follows the amount until edited.
  const [wholeMode, setWholeMode] = useState<string | null>(null);
  const [filledFor, setFilledFor] = useState<string | null>(null);

  useEffect(() => {
    fetchPaymentModes();
  }, [fetchPaymentModes]);

  // Server totals stand while the discount is the one the server already has.
  // A merged bill's stored discounts are never touched.
  const storedDiscount = target.discountAmount || 0;
  const isStored = (value: number | null) => value === null
    ? !target.discountPercentage && !storedDiscount
    : discountType === 'percentage'
      ? value === target.discountPercentage
      : !target.discountPercentage && value === storedDiscount;
  const unchanged = merged || isStored(sentDiscount);
  const previewValue = sentDiscount ?? 0;
  const previewed = !unchanged && preview && preview.type === discountType && preview.value === previewValue
    ? preview.totals
    : null;
  const totalPending = isPreviewing || (!unchanged && !previewed);
  const noRounding = Boolean(posProfile?.disable_rounded_total);
  const serverTotal = (grand: number, rounded: number) => (noRounding ? grand : rounded || grand);
  const subtotal = target.grandTotal + storedDiscount;
  const appliedDiscount = previewed ? previewed.discount_amount : unchanged ? storedDiscount : 0;
  const total = previewed
    ? serverTotal(previewed.grand_total, previewed.rounded_total)
    : serverTotal(target.grandTotal, target.roundedTotal);
  const adjustment = totalPending ? 0 : round2(total - (subtotal - appliedDiscount));

  const loyaltyPoints = !merged && options.loyaltyPoints && options.loyaltyPoints > 0 ? options.loyaltyPoints : 0;
  const loyaltyAmount = loyaltyPoints ? options.loyaltyAmount || 0 : 0;
  const amountDue = Math.max(0, round2(total - loyaltyAmount));

  const modeIds: string[] = paymentModes;

  // Refilled while rendering, not in an effect: no frame may show (or pay) the old amount.
  const fillKey = JSON.stringify([amountDue, modeIds]);
  if (fillKey !== filledFor) {
    setFilledFor(fillKey);
    setPaymentInputs(prev => {
      const entered = Object.keys(prev).filter(id => prev[id] !== '');
      const amount = amountDue ? String(amountDue) : '';
      // Also when nothing is entered: the due may have passed through 0.
      if (wholeMode && entered.every(id => id === wholeMode)) return { [wholeMode]: amount };
      // The default mode is filled only while nothing is entered on another one.
      return modeIds.includes(DEFAULT_PAYMENT_MODE) && entered.every(id => id === DEFAULT_PAYMENT_MODE)
        ? { ...prev, [DEFAULT_PAYMENT_MODE]: amount }
        : prev;
    });
  }

  // Nothing is collected on a bill with nothing due, whatever a field still holds.
  const payments = (amountDue > 0 ? modeIds : [])
    .map(id => ({ mode_of_payment: id, amount: parseFloat(paymentInputs[id] || '') }))
    .filter(payment => payment.amount > 0);
  const paymentsTotal = payments.reduce((sum, payment) => sum + payment.amount, 0);
  const shortfall = amountDue - paymentsTotal;
  const isShort = shortfall > 0.005;
  const change = Math.max(0, round2(paymentsTotal - amountDue));
  const allowPartial = Number(
    (posProfile as { allow_partial_payment?: number } | null)?.allow_partial_payment
  ) === 1;
  const shortBlocked = isShort && !allowPartial;
  // Change can only be handed back from cash, so nothing else may exceed the amount due.
  const cashMode = modeIds.includes(DEFAULT_PAYMENT_MODE) ? DEFAULT_PAYMENT_MODE : modeIds[0];
  // Only a mode really named Cash is known to be cash; without one nothing is refused as over-tendered.
  const nonCashTotal = modeIds.includes(DEFAULT_PAYMENT_MODE)
    ? payments.reduce((sum, p) => (p.mode_of_payment === DEFAULT_PAYMENT_MODE ? sum : sum + p.amount), 0)
    : 0;
  const overTender = nonCashTotal > amountDue + 0.005;

  const remainingFor = (inputs: { [mode: string]: string }, currentId: string) => {
    const entered = Object.entries(inputs)
      .filter(([id]) => id !== currentId)
      .reduce((sum, [, value]) => sum + (parseFloat(value) || 0), 0);
    return Math.max(0, round2(amountDue - entered));
  };

  const setPaymentInput = (id: string, value: string) => {
    setWholeMode(null);
    setPaymentInputs(inputs => ({ ...inputs, [id]: value }));
  };

  /** Fills an empty or zero field with what is still to be paid. */
  const focusPaymentInput = (id: string) =>
    setPaymentInputs(inputs => {
      if (inputs[id] && parseFloat(inputs[id]) !== 0) return inputs;
      const remaining = remainingFor(inputs, id);
      return { ...inputs, [id]: remaining > 0 ? String(remaining) : '' };
    });

  /** Puts the whole amount on one mode. */
  const payWith = (id: string) => {
    setWholeMode(id);
    setPaymentInputs(amountDue > 0 ? { [id]: String(amountDue) } : {});
  };

  const cancelPreview = () => {
    previewRequest.current++;
    previewingValue.current = 0;
    setPreviewing(false);
  };

  /** A value of 0 asks for the totals without the stored discount. */
  const loadPreview = async (value: number) => {
    const request = ++previewRequest.current;
    previewingValue.current = value;
    setPreviewing(true);
    setError(null);
    try {
      const totals = await previewBillDiscount(target.invoice, discountType, value);
      if (request !== previewRequest.current) return;
      setPreview({ type: discountType, value, totals });
      if (value) setAppliedValue(value);
    } catch (err) {
      if (request !== previewRequest.current) return;
      console.error('Discount preview failed:', err);
      setError(parseFrappeError(err, t('errors.discount_preview_failed')));
    }
    previewingValue.current = 0;
    setPreviewing(false);
  };

  const removingDiscount = !unchanged && sentDiscount === null;
  useEffect(() => {
    if (removingDiscount && !previewed && !isPreviewing && !error) void loadPreview(0);
    // A failed preview is not retried until the discount is edited, which clears the error.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [removingDiscount, discountType, isPreviewing, error]);

  const applyDiscount = () => {
    if (merged) return;
    const value = parseFloat(discountValue);
    if (isNaN(value) || value <= 0) {
      setError(t('errors.invalid_discount'));
      return;
    }
    if (discountType === 'percentage') {
      if (value > 100) {
        setError(t('errors.discount_exceeds_max'));
        return;
      }
    } else if (value > subtotal) {
      setError(t('errors.discount_amount_exceeds_total'));
      return;
    }
    if (isStored(value)) {
      cancelPreview();
      setAppliedValue(value);
      setError(null);
      return;
    }
    setAppliedValue(null);
    void loadPreview(value);
  };

  // Editing the value after Apply drops the applied discount until Apply is clicked again
  const setDiscountValue = (value: string) => {
    setValue(value);
    setError(null);
    if (previewingValue.current && parseFloat(value) !== previewingValue.current) cancelPreview();
    if (appliedValue !== null && parseFloat(value) !== appliedValue) setAppliedValue(null);
  };

  const setDiscountType = (type: DiscountType) => {
    if (type === discountType) return;
    cancelPreview();
    setType(type);
    setValue('');
    setAppliedValue(null);
    setError(null);
  };

  const printSignature = `${target.invoice}:${discountType}:${sentDiscount}:${loyaltyPoints}`;
  const printed = printedAs === printSignature || (target.printed && !target.changedAfterPrint && !isReprintRequired(target.invoice));
  const needsPrint = !canTogglePrint && !printed;
  const mode: 'pay' | 'print-and-pay' = needsPrint || (canTogglePrint && printInvoice) ? 'print-and-pay' : 'pay';

  // Lines held back on this till must be fired or removed before the bill is settled.
  const hasLater = useFireLater(s =>
    Boolean(s.byInvoice[target.invoice] || (target.mergedInvoice && s.byInvoice[target.mergedInvoice]))
  );
  const mayBill = canBill(posProfile, user?.roles, user?.name);
  const blocked: PaymentBlock | null = !mayBill
    ? 'role'
    : store.savedInvoice?.name === target.invoice && isCartDirty(store)
      ? 'dirty'
      : settled
        ? 'not_draft'
        : hasLater
          ? 'later'
          : overTender
            ? 'over_tender'
            : null;
  const blockedReason = blocked && {
    role: t('errors.billing_role_required'),
    dirty: t('errors.unsent_changes'),
    not_draft: t('errors.bill_not_draft'),
    later: t('register_extras.pay_later'),
    over_tender: t('payment.non_cash_over'),
  }[blocked];

  // The server refuses a POS Invoice without a payment row, so nothing due sends a zero one.
  const zeroMode = wholeMode ?? (modeIds.includes(DEFAULT_PAYMENT_MODE) ? DEFAULT_PAYMENT_MODE : modeIds[0]);
  const hasTender = payments.length > 0 || (amountDue === 0 && Boolean(zeroMode));
  const canPay = !blocked && !isProcessing && !totalPending && !shortBlocked && hasTender;

  const buildInvoicePayload = (submit: 0 | 1) => ({
    // Omitted for a merged bill, so the server leaves the stored discounts alone.
    ...(merged ? {} : { additionalDiscount: sentDiscount, discountType }),
    cashier: options.cashier ?? posProfile?.cashier ?? '',
    customer: target.customer,
    invoice: target.invoice,
    owner: options.owner ?? posProfile?.cashier ?? '',
    payments: amountDue > 0 ? payments : [{ mode_of_payment: zeroMode, amount: 0 }],
    pos_profile: options.posProfile ?? posProfile?.name ?? '',
    table: target.table,
    submit_invoice: submit,
    ...(loyaltyPoints ? { loyalty_points: loyaltyPoints } : {}),
  });

  // A draft save moves the bill's modified time; the cart must follow or its next send is refused.
  const refetch = async (): Promise<POSInvoice | null> => {
    try {
      const doc = await fetchInvoiceByName(target.invoice);
      if (!doc?.name) return null;
      if (doc.docstatus) {
        setSettled(true);
        return doc;
      }
      const now = usePOSStore.getState();
      if (now.savedInvoice?.name === doc.name && !isCartDirty(now)) {
        now.loadSavedInvoice(doc, { table: now.selectedTable, room: now.selectedRoom });
      }
      return doc;
    } catch (err) {
      console.error('Failed to refetch bill:', err);
      return null;
    }
  };

  const pay = async (): Promise<boolean> => {
    if (blocked || totalPending || shortBlocked || !hasTender || inFlight.has(target.invoice)) return false;
    inFlight.add(target.invoice);

    const printing = mode === 'print-and-pay';
    let printWindow: Window | null | undefined;
    let handedOver = false;
    let requested = false;
    const fail = async (message: string) => {
      setError(message);
      // The panel may be gone by now, so the message is also a toast.
      showToast.error(message);
      if (!handedOver) printWindow?.close();
      if (requested) options.onFailed?.({ error: message, invoice: await refetch() });
    };

    let paid = false;
    try {
      usePOSStore.setState?.({ isPaying: true });
      setIsProcessing(true);
      setError(null);

      if (printing) {
        if (!posProfile) throw new Error(t('errors.pos_profile_not_found'));
        // Opened before any await, while the browser still counts this as the click.
        printWindow = openPrintWindow(posProfile);
        const browser = posProfile.print_type !== 'qz' && posProfile.print_type !== 'network';
        if (browser && !printWindow) throw new PrintBlockedError();
      }

      requested = true;
      await call.post(MAKE_INVOICE, buildInvoicePayload(printing ? 0 : 1));

      if (printing) {
        try {
          handedOver = true;
          await printOrder({
            orderId: target.invoice,
            posProfile: posProfile!,
            printFormat: resolvePrintFormat(
              { custom_merged_pos_invoice: target.mergedInvoice },
              posProfile!.print_format,
            ),
            printWindow,
          });
        } catch (printErr) {
          console.error('Print failed:', printErr);
          handedOver = false;
          const reason = (printErr as Error)?.message || parseFrappeError(printErr) || 'Unknown error';
          const message = `${t('errors.print_failed', { reason })} ${t('payment.payment_not_processed')}`;
          await fail(message);
          return false;
        }
        markBillPrinted(target.invoice);
        setPrintedAs(printSignature);
        await call.post(SUBMIT_INVOICE, { invoice: target.invoice });
      }
      paid = true;
    } catch (err) {
      console.error('Payment failed:', err);
      const message = err instanceof PrintBlockedError
        ? err.message
        : parseFrappeError(err, t('errors.payment_failed'));
      await fail(message);
    } finally {
      inFlight.delete(target.invoice);
      usePOSStore.setState?.({ isPaying: inFlight.size > 0 });
      setIsProcessing(false);
    }

    if (!paid) return false;
    setSettled(true);
    if (
      Number(posProfile?.custom_enable_cash_drawer) === 1
      && payments.some(payment => payment.mode_of_payment === DEFAULT_PAYMENT_MODE)
    ) {
      // Not awaited: the drawer must never hold up or fail a taken payment.
      void openCashDrawer(posProfile);
    }
    usePOSStore.setState?.({ lastPayment: { invoice: target.invoice, change } });
    const changeNote = change > 0 ? ` ${t('payment.change_due', { amount: formatCurrency(change) })}` : '';
    showToast.success(`${t('payment.success', { amount: formatCurrency(paymentsTotal) })}${changeNote}`);
    // The payment is done; an error in the follow-up must not read as a failed payment.
    try {
      await options.onPaid?.({ invoice: target.invoice, change });
    } catch (err) {
      console.error('After payment:', err);
    }
    return true;
  };

  return {
    paymentModes,
    currencySymbol,
    discountEnabled: posProfile?.enable_discount === 1,
    discountLocked: merged,
    discountType,
    setDiscountType,
    discountValue,
    setDiscountValue,
    applyDiscount,
    appliedDiscount,
    isPreviewing,
    subtotal,
    adjustment,
    total,
    loyaltyAmount,
    amountDue,
    paymentInputs,
    setPaymentInput,
    focusPaymentInput,
    payWith,
    payments,
    paymentsTotal,
    shortfall,
    isShort,
    change,
    canTogglePrint,
    printInvoice,
    setPrintInvoice,
    needsPrint,
    mode,
    blocked,
    blockedReason,
    canPay,
    isProcessing,
    error,
    pay,
  };
}
