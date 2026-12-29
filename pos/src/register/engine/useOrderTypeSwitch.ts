import { createElement, Fragment, useState, type ReactNode } from 'react';
import { ConfirmDialog, showToast } from '@ury/ui';
import { isUserRestrictedFromTableOrders } from '@ury/core';
import TableSelectionDialog from '../../components/TableSelectionDialog';
import { DINE_IN, ORDER_TYPES, orderTypeLabel, type OrderType } from '../../data/order-types';
import { t } from '../../i18n';
import { isCartLocked, usePOSStore } from '../../store/pos-store';
import { useRootStore } from '../../store/root-store';
import type { OrderTypeSwitch } from './types';
import { useSendOrder } from './useSendOrder';

export interface OrderTypeOption {
  value: OrderType;
  icon: (typeof ORDER_TYPES)[number]['icon'];
  label: string;
  disabled: boolean;
  /** Why this type cannot be picked, when there is something to say. */
  reason?: string;
}

export interface SwitchToOptions {
  aggregator?: string;
  /** Runs once the type is in the store; not when the table picker has to open first. */
  onApplied?: () => void;
}

/** Order type and table changes that keep the cart. Render `dialogs` once. */
export function useOrderTypeSwitch({ disabled: off = false }: { disabled?: boolean } = {}) {
  const store = usePOSStore();
  const user = useRootStore(root => root.user);
  const { isSending } = useSendOrder();
  const [showTables, setShowTables] = useState(false);
  const [pending, setPending] = useState<{ change: OrderTypeSwitch; onApplied?: () => void } | null>(null);
  // Restored when the table dialog is closed without a pick.
  const [previous, setPrevious] = useState<{ type: OrderType; aggregator?: string } | null>(null);

  const current = store.selectedOrderType;
  const disabled = off || isCartLocked(store) || isSending || store.orderLoading;
  const typeLocked = store.isUpdatingOrder && !store.posProfile?.edit_order_type;
  const restricted = isUserRestrictedFromTableOrders(user, store.posProfile);

  const types: OrderTypeOption[] = ORDER_TYPES.map(({ value, icon }) => {
    const dineInBlocked = value === DINE_IN && restricted;
    const locked = typeLocked && value !== current;
    return {
      value,
      icon,
      label: orderTypeLabel(value),
      disabled: disabled || dineInBlocked || locked,
      reason: dineInBlocked ? t('errors.dine_in_restricted') : locked ? t('bill_header.type_locked') : undefined,
    };
  });

  const openTables = () => {
    // Unsent lines of a new order move to the picked table instead of being cleared.
    const state = usePOSStore.getState();
    if (!state.isUpdatingOrder && state.activeOrders.length > 0) {
      usePOSStore.setState({ carryCartToTable: true });
    }
    setShowTables(true);
  };

  const applied = (onApplied?: () => void) => {
    const state = usePOSStore.getState();
    if (state.selectedOrderType === DINE_IN && !state.selectedTable) openTables();
    else onApplied?.();
  };

  const switchTo = async (next: OrderType, { aggregator, onApplied }: SwitchToOptions = {}) => {
    const option = types.find(type => type.value === next);
    if (option?.disabled) return;
    const before = { type: current, aggregator: store.selectedAggregator?.customer };
    const result = await usePOSStore.getState()
      .switchOrderTypeKeepingCart(next, aggregator ? { aggregator } : undefined);
    if (result.blocked === 'menu_failed') showToast.error(t('bill_header.menu_failed'));
    if (result.blocked === 'merged') showToast.error(t('errors.merged_bill_locked'));
    if (result.blocked) return;
    if (next !== before.type) setPrevious(before);
    if (result.applied) applied(onApplied);
    else setPending({ change: result, onApplied });
  };

  /** Opens the table picker, switching to Dine In first when needed. */
  const openTablePicker = () => {
    const dineIn = types.find(type => type.value === DINE_IN)!;
    if (dineIn.disabled) {
      showToast.error(dineIn.reason ?? t('register_keys.table_unavailable'));
      return;
    }
    if (current === DINE_IN) openTables();
    else void switchTo(DINE_IN);
  };

  const confirmRemoval = () => {
    const asked = pending;
    setPending(null);
    if (!asked?.change.confirm()) showToast.error(t('bill_header.order_changed'));
    else applied(asked.onApplied);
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

  const dialogs: ReactNode = createElement(
    Fragment,
    null,
    showTables ? createElement(TableSelectionDialog, { onClose: closeTables }) : null,
    createElement(ConfirmDialog, {
      open: pending !== null,
      onOpenChange: (open: boolean) => {
        if (!open) setPending(null);
      },
      title: t('bill_header.remove_title'),
      description: t('bill_header.remove_description', {
        items: pending?.change.removed.map(line => line.name).join(', ') ?? '',
      }),
      cancelLabel: t('common.cancel'),
      confirmLabel: t('bill_header.remove_confirm'),
      confirmVariant: 'danger',
      onConfirm: confirmRemoval,
    }),
  );

  return { types, current, switchTo, openTablePicker, dialogs };
}
