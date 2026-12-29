import { create } from 'zustand';
import { isUserRestrictedFromTableOrders } from '@ury/core';
import { showToast } from '@ury/ui';
import { DINE_IN, orderTypeLabel } from '../../../data/order-types';
import { t } from '../../../i18n';
import { formatMergedTableLabel } from '../../../lib/table-utils';
import { isCartDirty, isCartLocked, usePOSStore } from '../../../store/pos-store';
import { useRootStore } from '../../../store/root-store';
import { canBill } from '../billing-role';
import { newBill, useBill } from '../useBill';
import { payTargetFromSaved, type PaymentTarget } from '../usePayment';
import { useSendOrder } from '../useSendOrder';

// Shared by every caller, so a hotkey opens the dialogs the buttons render.
export const useRegisterDialogs = create<{ confirmNew: boolean; paying: string | null }>(() => ({
  confirmNew: false,
  paying: null,
}));

let payStarting = false;

export interface RegisterActionsOptions {
  /** Takes the payment itself; without it `RegisterActions` opens the pay panel. */
  onPay?: (target: PaymentTarget) => void;
  /** Keep the order on screen after Send. */
  keepOpenOnSend?: boolean;
}

/** Why a payment cannot start, ignoring unsent changes (pay sends those first). */
const payRefusal = (): string | null => {
  const state = usePOSStore.getState();
  const user = useRootStore.getState().user;
  if (!canBill(state.posProfile, user?.roles, user?.name)) return t('errors.billing_role_required');
  if (state.activeOrders.some(line => line.fireLater)) return t('register_extras.pay_later');
  if (!state.activeOrders.some(line => line.quantity > 0)) return t('errors.empty_order');
  if (state.savedInvoice && state.savedInvoice.docstatus !== 0) return t('errors.bill_not_draft');
  return null;
};

export function useRegisterActions({ onPay, keepOpenOnSend = false }: RegisterActionsOptions = {}) {
  const bill = useBill();
  const { send: sendOrder, isSending } = useSendOrder();
  const locked = usePOSStore(isCartLocked);
  const loading = usePOSStore(s => s.orderLoading);
  const isPaying = usePOSStore(s => s.isPaying);
  useRootStore(s => s.user);

  const busy = isSending || loading || isPaying;
  const hasLines = bill.items.some(line => line.quantity > 0);
  const canSend = hasLines && !locked && !busy && (!bill.isSaved || bill.isDirty);
  const payBlockedReason = hasLines ? payRefusal() : null;
  const canPay = hasLines && !busy && !payBlockedReason;
  const printFirst = bill.needsPrint || (bill.printRequired && (!bill.isSaved || bill.isDirty));

  const send = () => sendOrder({ keepOpen: keepOpenOnSend });

  /** Sends unsent changes first, then takes the payment of the saved bill. */
  const pay = async (): Promise<boolean> => {
    if (payStarting) return false;
    const refusal = payRefusal();
    if (refusal) {
      showToast.error(refusal);
      return false;
    }
    payStarting = true;
    try {
      const state = usePOSStore.getState();
      // Dine In needs its table before anything is sent; the send says so otherwise.
      if (!state.savedInvoice && state.selectedOrderType === DINE_IN) {
        if (isUserRestrictedFromTableOrders(useRootStore.getState().user, state.posProfile)) {
          showToast.error(t('errors.dine_in_restricted'));
          return false;
        }
        if (!state.selectedTable) {
          showToast.error(t('errors.select_table', { order_type: orderTypeLabel(DINE_IN) }));
          return false;
        }
      }
      if (!state.savedInvoice || isCartDirty(state)) {
        const sent = await sendOrder({ keepOpen: true });
        if (!sent.ok) return false;
      }
      const saved = usePOSStore.getState().savedInvoice;
      if (!saved) return false;
      const target = payTargetFromSaved(
        saved,
        saved.table ? formatMergedTableLabel(saved.table, saved.mergedTables) : null,
      );
      if (onPay) onPay(target);
      else useRegisterDialogs.setState({ paying: saved.name });
      return true;
    } finally {
      payStarting = false;
    }
  };

  /** Starts an empty order, asking first when there are unsent changes. */
  const newOrder = () => {
    if (newBill() === 'dirty') useRegisterDialogs.setState({ confirmNew: true });
  };

  return {
    send,
    pay,
    newOrder,
    canSend,
    canPay,
    isSending,
    isPaying,
    payLabel: t(printFirst ? 'payment.print_and_pay' : 'payment.pay'),
    payBlockedReason,
  };
}
