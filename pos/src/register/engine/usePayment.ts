import { useEffect, useState } from 'react';
import { call, formatCurrency, parseFrappeError } from '@ury/core';
import { showToast } from '@ury/ui';
import { DEFAULT_PAYMENT_MODE } from '../../data/order-types';
import { t } from '../../i18n';
import { getCombinedOrderTotals, isMergedBill, resolvePrintFormat } from '../../lib/invoice-api';
import { fetchInvoiceByName, type POSInvoice } from '../../lib/order-api';
import { openPrintWindow, PrintBlockedError, printOrder } from '../../lib/print';
import { isCartDirty, usePOSStore } from '../../store/pos-store';
import { useRootStore } from '../../store/root-store';
import { isReprintRequired, markBillPrinted } from './useBill';
import type { PayTarget, SavedInvoice } from './types';

const MAKE_INVOICE = 'ury.ury.doctype.ury_order.ury_order.make_invoice';
const SUBMIT_INVOICE = 'ury.ury.doctype.ury_order.ury_order.submit_order_invoice';
const BILLING_BYPASS = ['System Manager', 'Administrator'];
const CASH_STEPS = [5, 10, 20, 50, 100, 500, 1000];

// Bills being paid right now, shared so no second caller or tap can pay the same one.
const inFlight = new Set<string>();

export type DiscountType = 'percentage' | 'amount';
export type PaymentBlock = 'role' | 'dirty' | 'not_draft';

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

/** The pay target of the bill in the cart, with the combined total for a merged bill. */
export function payTargetFromSaved(saved: SavedInvoice, tableLabel?: string | null): PayTarget {
  const merged = isMergedBill({ custom_merged_pos_invoice: saved.mergedInvoice });
  const combined = merged
    ? getCombinedOrderTotals({ rounded_total: saved.roundedTotal, custom_merged_total: saved.mergedTotal })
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

export function usePayment(target: PayTarget, options: PaymentOptions = {}) {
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

  const [printInvoice, setPrintInvoice] = useState(canTogglePrint);
  const [isProcessing, setIsProcessing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [settled, setSettled] = useState(false);
  // What was on the bill when this screen last printed it.
  const [printedAs, setPrintedAs] = useState<string | null>(null);
  const [paymentInputs, setPaymentInputs] = useState<{ [mode: string]: string }>({});

  useEffect(() => {
    fetchPaymentModes();
  }, [fetchPaymentModes]);

  // Server totals stand while the discount is the one the server already has.
  const storedDiscount = target.discountAmount || 0;
  const unchanged = sentDiscount === null
    ? !target.discountPercentage && !storedDiscount
    : discountType === 'percentage'
      ? sentDiscount === target.discountPercentage
      : !target.discountPercentage && sentDiscount === storedDiscount;
  const subtotal = target.grandTotal + storedDiscount;
  let appliedDiscount = 0;
  if (sentDiscount !== null) {
    if (unchanged) appliedDiscount = storedDiscount;
    else appliedDiscount = discountType === 'percentage' ? (subtotal * sentDiscount) / 100 : sentDiscount;
  }
  const discounted = Math.max(0, subtotal - appliedDiscount);
  const noRounding = Boolean(posProfile?.disable_rounded_total);
  let total: number;
  if (unchanged) {
    total = noRounding ? target.grandTotal : target.roundedTotal || target.grandTotal;
  } else if (noRounding) {
    total = round2(discounted);
  } else {
    // A preview only: if discount is applied, round up; else, round normally
    total = appliedDiscount > 0 ? Math.ceil(discounted) : Math.round(discounted);
  }
  const adjustment = round2(total - discounted);

  const loyaltyPoints = !merged && options.loyaltyPoints && options.loyaltyPoints > 0 ? options.loyaltyPoints : 0;
  const loyaltyAmount = loyaltyPoints ? options.loyaltyAmount || 0 : 0;
  const amountDue = Math.max(0, round2(total - loyaltyAmount));

  const modeIds: string[] = paymentModes;
  const payments = modeIds
    .map(id => ({ mode_of_payment: id, amount: parseFloat(paymentInputs[id] || '') }))
    .filter(payment => payment.amount > 0);
  const paymentsTotal = payments.reduce((sum, payment) => sum + payment.amount, 0);
  const shortfall = amountDue - paymentsTotal;
  const isShort = shortfall > 0.005;
  const change = Math.max(0, round2(paymentsTotal - amountDue));

  useEffect(() => {
    // Autofill the default mode while no other mode has been entered
    if (modeIds.includes(DEFAULT_PAYMENT_MODE) && Object.keys(paymentInputs).length <= 1 && (amountDue || loyaltyAmount)) {
      setPaymentInputs(prev => ({ ...prev, [DEFAULT_PAYMENT_MODE]: amountDue ? String(amountDue) : '' }));
    }
    // Only a new amount or mode list refills; typing must not.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [amountDue, paymentModes]);

  const remainingFor = (inputs: { [mode: string]: string }, currentId: string) => {
    const entered = Object.entries(inputs)
      .filter(([id]) => id !== currentId)
      .reduce((sum, [, value]) => sum + (parseFloat(value) || 0), 0);
    return Math.max(0, round2(amountDue - entered));
  };

  const setPaymentInput = (id: string, value: string) =>
    setPaymentInputs(inputs => ({ ...inputs, [id]: value }));

  /** Fills an empty or zero field with what is still to be paid. */
  const focusPaymentInput = (id: string) =>
    setPaymentInputs(inputs => {
      if (inputs[id] && parseFloat(inputs[id]) !== 0) return inputs;
      const remaining = remainingFor(inputs, id);
      return { ...inputs, [id]: remaining > 0 ? String(remaining) : '' };
    });

  /** Puts the whole amount on one mode. */
  const payWith = (id: string) =>
    setPaymentInputs(amountDue > 0 ? { [id]: String(amountDue) } : {});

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
    setAppliedValue(value);
    setError(null);
  };

  // Editing the value after Apply drops the applied discount until Apply is clicked again
  const setDiscountValue = (value: string) => {
    setValue(value);
    if (appliedValue !== null && parseFloat(value) !== appliedValue) setAppliedValue(null);
  };

  const setDiscountType = (type: DiscountType) => {
    if (type === discountType) return;
    setType(type);
    setValue('');
    setAppliedValue(null);
    setError(null);
  };

  const printSignature = `${target.invoice}:${discountType}:${sentDiscount}:${loyaltyPoints}`;
  const printed = printedAs === printSignature || (target.printed && !isReprintRequired(target.invoice));
  const needsPrint = !canTogglePrint && !printed;
  const mode: 'pay' | 'print-and-pay' = needsPrint || (canTogglePrint && printInvoice) ? 'print-and-pay' : 'pay';

  const billingRoles = posProfile?.role_allowed_for_billing?.map(row => row.role) || [];
  const mayBill = billingRoles.length === 0
    || user?.name === 'Administrator'
    || Boolean(user?.roles?.some(role => billingRoles.includes(role) || BILLING_BYPASS.includes(role)));
  const blocked: PaymentBlock | null = !mayBill
    ? 'role'
    : store.savedInvoice?.name === target.invoice && isCartDirty(store)
      ? 'dirty'
      : settled
        ? 'not_draft'
        : null;
  const blockedReason = blocked && {
    role: t('errors.billing_role_required'),
    dirty: t('errors.unsent_changes'),
    not_draft: t('errors.bill_not_draft'),
  }[blocked];

  const hasTender = payments.length > 0 || (loyaltyPoints > 0 && amountDue === 0);
  const canPay = !blocked && !isProcessing && hasTender;

  const buildInvoicePayload = (submit: 0 | 1) => ({
    additionalDiscount: sentDiscount,
    discountType,
    cashier: options.cashier ?? posProfile?.cashier ?? '',
    customer: target.customer,
    invoice: target.invoice,
    owner: options.owner ?? posProfile?.cashier ?? '',
    payments,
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
    if (blocked || !hasTender || inFlight.has(target.invoice)) return false;
    inFlight.add(target.invoice);

    const printing = mode === 'print-and-pay';
    let printWindow: Window | null | undefined;
    let handedOver = false;
    let requested = false;
    const fail = async (message: string) => {
      setError(message);
      if (!handedOver) printWindow?.close();
      if (requested) options.onFailed?.({ error: message, invoice: await refetch() });
    };

    let paid = false;
    try {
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
          showToast.error(message);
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
      setIsProcessing(false);
    }

    if (!paid) return false;
    setSettled(true);
    showToast.success(t('payment.success', { amount: formatCurrency(paymentsTotal) }));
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
