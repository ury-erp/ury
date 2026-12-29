import { useState } from 'react';
import { isUserRestrictedFromTableOrders } from '@ury/core';
import { ConfirmDialog, cn, showToast } from '@ury/ui';
import TableSelectionDialog from '../../../components/TableSelectionDialog';
import { DINE_IN, ORDER_TYPES, orderTypeLabel, type OrderType } from '../../../data/order-types';
import { t } from '../../../i18n';
import { isCartDirty, isCartLocked, usePOSStore } from '../../../store/pos-store';
import { useRootStore } from '../../../store/root-store';
import type { OrderTypeSwitch } from '../../engine/types';
import { useSendOrder } from '../../engine/useSendOrder';

const COLOURS: Record<OrderType, string> = {
  'Dine In': 'bg-blue-700',
  'Take Away': 'bg-emerald-700',
  Delivery: 'bg-amber-700',
  'Phone In': 'bg-violet-700',
  Aggregators: 'bg-rose-700',
};

/** Large order type keys: each sets the type and sends the order as that type. */
export function TypeKeys() {
  const store = usePOSStore();
  const user = useRootStore(s => s.user);
  const { send, isSending } = useSendOrder();
  const [pending, setPending] = useState<OrderTypeSwitch | null>(null);
  const [showTables, setShowTables] = useState(false);
  const [previous, setPrevious] = useState<{ type: OrderType; aggregator?: string } | null>(null);

  const { selectedOrderType: type, posProfile, activeOrders } = store;
  const disabled = isSending || store.orderLoading || isCartLocked(store);
  const typeLocked = store.isUpdatingOrder && !posProfile?.edit_order_type;
  const restricted = isUserRestrictedFromTableOrders(user, posProfile);
  const hasLines = activeOrders.some(line => line.quantity > 0);

  const sendAs = async (next: OrderType) => {
    const state = usePOSStore.getState();
    if (next === DINE_IN && !state.selectedTable) {
      // Unsent lines of a new order move to the picked table instead of being cleared.
      if (!state.isUpdatingOrder && state.activeOrders.length > 0) usePOSStore.setState({ carryCartToTable: true });
      setShowTables(true);
      return;
    }
    if (!state.activeOrders.some(line => line.quantity > 0)) return;
    if (state.savedInvoice && !isCartDirty(state)) {
      showToast.info(t('pos_mode.classic.nothing_to_send'));
      return;
    }
    await send();
  };

  const tap = async (next: OrderType) => {
    if (next !== type) {
      const before = { type, aggregator: store.selectedAggregator?.customer };
      const result = await usePOSStore.getState().switchOrderTypeKeepingCart(next);
      if (result.blocked === 'menu_failed') showToast.error(t('bill_header.menu_failed'));
      if (result.blocked === 'merged') showToast.error(t('errors.merged_bill_locked'));
      if (result.blocked) return;
      setPrevious(before);
      if (!result.applied) {
        setPending(result);
        return;
      }
      // The aggregator is picked in the header before anything can be sent.
      if (next === 'Aggregators' && !usePOSStore.getState().selectedAggregator) return;
    }
    await sendAs(next);
  };

  const closeTables = () => {
    setShowTables(false);
    const state = usePOSStore.getState();
    if (state.selectedOrderType !== DINE_IN || state.selectedTable) return;
    usePOSStore.setState({ carryCartToTable: false });
    if (previous && previous.type !== DINE_IN) {
      void state.switchOrderTypeKeepingCart(previous.type, { aggregator: previous.aggregator });
    }
  };

  return (
    <>
      <div role="group" aria-label={t('pos_mode.classic.send_as')} className="grid grid-cols-5 gap-1 px-1 pb-1">
        {ORDER_TYPES.map(({ value, icon: Icon }) => {
          const blocked = value === DINE_IN && restricted;
          return (
            <button
              key={value}
              type="button"
              aria-pressed={type === value}
              disabled={disabled || blocked || (typeLocked && value !== type)}
              title={blocked
                ? t('errors.dine_in_restricted')
                : typeLocked && value !== type ? t('bill_header.type_locked') : undefined}
              className={cn(
                'flex min-h-16 min-w-0 flex-col items-center justify-center gap-0.5 break-words rounded-md px-0.5 text-center text-xs font-bold xl:text-sm leading-tight text-white',
                'focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-gray-900 disabled:opacity-40',
                COLOURS[value],
                type === value && 'ring-4 ring-inset ring-gray-900',
              )}
              onClick={() => void tap(value)}
            >
              <Icon className="h-5 w-5" />
              {orderTypeLabel(value)}
              {hasLines && <span className="text-xs font-normal">{t('register_extras.send')}</span>}
            </button>
          );
        })}
      </div>
      {restricted && <p className="px-2 text-xs text-gray-600">{t('errors.dine_in_restricted')}</p>}
      {typeLocked && <p className="px-2 text-xs text-gray-600">{t('bill_header.type_locked')}</p>}

      {showTables && <TableSelectionDialog onClose={closeTables} />}
      <ConfirmDialog
        open={pending !== null}
        onOpenChange={open => {
          if (!open) setPending(null);
        }}
        title={t('bill_header.remove_title')}
        description={t('bill_header.remove_description', {
          items: pending?.removed.map(line => line.name).join(', ') ?? '',
        })}
        cancelLabel={t('common.cancel')}
        confirmLabel={t('bill_header.remove_confirm')}
        confirmVariant="danger"
        onConfirm={() => {
          const change = pending;
          setPending(null);
          if (!change?.confirm()) showToast.error(t('bill_header.order_changed'));
          else void sendAs(usePOSStore.getState().selectedOrderType);
        }}
      />
    </>
  );
}
