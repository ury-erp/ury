import { useCallback } from 'react';
import { create } from 'zustand';
import { createSendGuard, isServerAnswer, parseFrappeError } from '@ury/core';
import { showToast } from '@ury/ui';
import { DINE_IN, orderTypeLabel } from '../../data/order-types';
import { t } from '../../i18n';
import { orderCommentForSync, syncOrder, type POSInvoice } from '../../lib/order-api';
import { isCartLocked, takeCartSnapshot, usePOSStore } from '../../store/pos-store';
import { useRootStore } from '../../store/root-store';
import { linesToSend, saveLater } from './gaps/fire-later';
import { requireReprint } from './useBill';
import type { CartSnapshot, SendResult } from './types';

// One guard and one busy flag for every caller on screen: two send buttons must
// not send twice. Created lazily so importing the hook needs nothing from @ury/core.
let sendGuard: ReturnType<typeof createSendGuard> | null = null;
const useSending = create<{ isSending: boolean }>(() => ({ isSending: false }));

// The store carries the flag too, so cart edits can be refused during a send.
const setSending = (isSending: boolean) => {
  useSending.setState({ isSending });
  usePOSStore.setState({ isSending });
};

/** What the printed bill shows; a note change alone does not make it out of date. */
const billedContent = (snapshot: CartSnapshot) =>
  JSON.stringify([snapshot.orderType, snapshot.lines.map(line => [line.key, line.item, line.qty])]);

async function sendOrder({ keepOpen = false }: { keepOpen?: boolean } = {}): Promise<SendResult> {
  const guard = (sendGuard ??= createSendGuard());
  if (!guard.tryAcquire()) return { ok: false };
  let changedPrintedBill: string | null = null;
  try {
    const state = usePOSStore.getState();
    const {
      activeOrders,
      isUpdatingOrder,
      originalOrderType,
      posProfile,
      selectedOrderType,
      selectedTable,
      selectedRoom,
      selectedCustomer,
      selectedAggregator,
      paymentModes,
      orderId,
      orderComment,
      noOfPax,
      lastModifiedTime,
      savedInvoice,
    } = state;
    const user = useRootStore.getState().user;

    if (!posProfile) {
      throw new Error(t('errors.pos_profile_not_found'));
    }

    if (!user?.name) {
      throw new Error(t('errors.user_not_logged_in'));
    }

    if (state.isPaying) {
      showToast.error(t('errors.payment_in_progress'));
      return { ok: false };
    }

    if (isCartLocked(state)) {
      showToast.error(t('errors.merged_bill_locked'));
      return { ok: false };
    }

    // A table's order that is still loading could otherwise be replaced by these lines.
    if (state.orderLoading) {
      showToast.error(t('errors.order_loading'));
      return { ok: false };
    }

    const lines = linesToSend(activeOrders);
    if (!lines.some(item => item.quantity > 0)) {
      const allLater = lines.length < activeOrders.length;
      showToast.error(t(allLater ? 'register_extras.all_later' : 'errors.empty_order'));
      return { ok: false };
    }

    // Validate customer/aggregator details
    if (selectedOrderType === 'Aggregators') {
      if (!selectedAggregator?.customer) {
        showToast.error(t('errors.select_aggregator'));
        return { ok: false };
      }
    } else if (!selectedCustomer?.name) {
      showToast.error(t('errors.select_customer'));
      return { ok: false };
    }

    // Validate table selection for dine-in orders
    if (selectedOrderType === DINE_IN && !selectedTable) {
      showToast.error(t('errors.select_table', { order_type: orderTypeLabel(DINE_IN) }));
      return { ok: false };
    }

    setSending(true);

    const leftDineIn = isUpdatingOrder && selectedOrderType !== 'Dine In' && selectedOrderType !== originalOrderType;
    const orderData = {
      items: lines.map(item => ({
        item: item.id,
        item_name: item.name,
        rate: item.selectedVariant?.price || item.price,
        qty: item.quantity,
        comment: item.comment || undefined,
        // Stable line identity — without it the server cannot tell a
        // quantity change on an existing line from a remove + re-add, and
        // a 1 -> 2 bump cancels the original KOT and re-fires a full one
        // instead of raising a +1 delta (B02b).
        reservation_line_key: item.reservationLineKey || item.uniqueId,
      })),
      no_of_pax: noOfPax,
      pos_profile: posProfile.name,
      order_type: selectedOrderType,
      // An edited invoice whose type changed to a non-Dine In type is sent without its table so the server releases it.
      table: (leftDineIn ? null : selectedTable) || undefined,
      room: (leftDineIn ? null : selectedRoom) || undefined,
      customer: selectedOrderType === 'Aggregators' ? selectedAggregator?.customer : selectedCustomer?.id,
      aggregator_id: selectedOrderType === 'Aggregators' ? selectedAggregator?.customer : undefined,
      cashier: posProfile.cashier,
      owner: posProfile.owner,
      mode_of_payment: paymentModes[0],
      last_invoice: isUpdatingOrder ? orderId : null,
      last_modified_time: isUpdatingOrder ? (lastModifiedTime || undefined) : undefined,
      invoice: isUpdatingOrder ? orderId : null,
      waiter: user.name,
      comments: orderCommentForSync(orderComment, isUpdatingOrder),
    };

    if (
      isUpdatingOrder
      && savedInvoice?.printed
      && savedInvoice.name === orderId
      && billedContent(takeCartSnapshot(state)) !== billedContent(savedInvoice.snapshot)
    ) {
      changedPrintedBill = savedInvoice.name;
    }

    const result = await syncOrder({ ...orderData, request_id: guard.requestIdFor(orderData) });
    // The server answered (accepted or rejected): the next send is a new request.
    guard.settle();

    // sync_order returns { status: 'Failure' } instead of throwing when the
    // write is rejected (stale last_modified_time, table already occupied,
    // or the invoice was already billed by another user).
    if (result?.message && typeof result.message === 'object' && 'status' in result.message && result.message.status === 'Failure') {
      showToast.error(isUpdatingOrder ? t('errors.order_modified') : t('errors.order_sync_failed'));
      return { ok: false };
    }

    const invoice = result?.message as POSInvoice;
    if (changedPrintedBill) requireReprint(changedPrintedBill);

    // Kept before the cart is reloaded or cleared, so the later lines come back with the bill.
    if (invoice?.name) saveLater(invoice.name, activeOrders);

    if (keepOpen) {
      // The table that was sent stays selected: it can be a merged partner of the invoice's table.
      usePOSStore.getState().loadSavedInvoice(
        invoice,
        orderData.table ? { table: orderData.table, room: orderData.room } : undefined,
      );
    } else {
      // Reset all states after successful order submission
      usePOSStore.getState().resetOrderState();
    }
    showToast.success(isUpdatingOrder ? t('success.order_updated') : t('success.order_created'));
    return { ok: true, invoice };
  } catch (error) {
    if (isServerAnswer(error)) guard.settle();
    // No answer: the change may have been saved, so the printed bill cannot be trusted.
    else if (changedPrintedBill) requireReprint(changedPrintedBill);
    console.error('Failed to sync order:', error);
    showToast.error(parseFrappeError(error, t('errors.failed_process_order')));
    return { ok: false };
  } finally {
    guard.release();
    setSending(false);
  }
}

export function useSendOrder() {
  const isSending = useSending(state => state.isSending);
  const send = useCallback(sendOrder, []);
  return { send, isSending };
}
