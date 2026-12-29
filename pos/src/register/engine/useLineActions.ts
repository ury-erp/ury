import { showToast } from '@ury/ui';
import { t } from '../../i18n';
import { isCartLocked, setFireLater, usePOSStore, type OrderItem } from '../../store/pos-store';
import type { BillActions } from './useBillActions';
import { useSendOrder } from './useSendOrder';

const round3 = (value: number) => Math.round(value * 1000) / 1000;

export interface LineActionsOptions {
  /** Units that can still be added (`useMenu().headroom`); undefined means no limit. */
  headroom?: (line: OrderItem) => number | undefined;
  /** When allowed, a saved row goes down on the server and raises the cancel-KOT. */
  reduce?: Pick<BillActions, 'reduceQty' | 'reducingItemKey'>;
  disabled?: boolean;
}

/** The rules for changing a cart line, shared by every mode. */
export function useLineActions({ headroom, reduce, disabled: off = false }: LineActionsOptions = {}) {
  const locked = usePOSStore(isCartLocked);
  const loading = usePOSStore(s => s.orderLoading);
  const paying = usePOSStore(s => s.isPaying);
  const { send, isSending } = useSendOrder();

  const setQty = (line: OrderItem, quantity: number) => {
    const state = usePOSStore.getState();
    // Checked before the server reduce, which the store's cart guard does not cover.
    const busy = state.isPaying
      ? 'errors.payment_in_progress'
      : state.isSending
        ? 'errors.send_in_progress'
        : state.orderLoading ? 'errors.order_loading' : null;
    if (busy) {
      showToast.error(t(busy));
      return;
    }
    const next = Math.max(0, round3(quantity));
    if (next < line.quantity && reduce?.reduceQty.allowed && line.invoiceItemName) {
      // The server takes printed rows down one step at a time.
      if (next === Math.max(0, round3(line.quantity - 1))) {
        void reduce.reduceQty.run({ name: line.invoiceItemName, item_name: line.name, qty: line.quantity });
      } else showToast.error(t('register_keys.use_minus'));
      return;
    }
    if (next <= 0) {
      void state.removeFromOrder(line.uniqueId!);
      return;
    }
    if (!state.validateQuantity(next)) {
      showToast.error(t('errors.max_quantity_reached'));
      return;
    }
    const left = headroom?.(line);
    if (left !== undefined && next - line.quantity > left) {
      showToast.error(t('cart.insufficient_capacity'));
      return;
    }
    void state.updateQuantity(line.uniqueId!, next);
  };

  return {
    locked,
    disabled: off || locked || loading || isSending || paying,
    setQty,
    inc: (line: OrderItem) => setQty(line, line.quantity + 1),
    dec: (line: OrderItem) => setQty(line, line.quantity - 1),
    remove: (line: OrderItem) => void usePOSStore.getState().removeFromOrder(line.uniqueId!),
    toggleLater: (line: OrderItem) => {
      setFireLater(line.uniqueId!, !line.fireLater);
      // A sent order goes to the kitchen at once; a new one includes the line when it is sent.
      if (line.fireLater && usePOSStore.getState().isUpdatingOrder) void send({ keepOpen: true });
    },
    note: (line: OrderItem, comment: string) => usePOSStore.getState().updateItemComment(line.uniqueId!, comment),
    atCapacity: (line: OrderItem) => {
      const left = headroom?.(line);
      return left !== undefined && left <= 0;
    },
    isReducing: (line: OrderItem) =>
      Boolean(line.invoiceItemName) && reduce?.reducingItemKey === line.invoiceItemName,
  };
}
