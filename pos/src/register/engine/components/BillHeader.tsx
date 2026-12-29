import { useEffect, useState } from 'react';
import { HandPlatter, Minus, Plus, UserCheck } from 'lucide-react';
import { Button, ConfirmDialog, Select, SelectItem, cn, showToast } from '@ury/ui';
import { isUserRestrictedFromTableOrders } from '@ury/core';
import { CustomerPicker } from '../../../components/CustomerPicker';
import TableSelectionDialog from '../../../components/TableSelectionDialog';
import { DINE_IN, ORDER_TYPES, orderTypeLabel, type OrderType } from '../../../data/order-types';
import { t } from '../../../i18n';
import { getAggregators, type Aggregator } from '../../../lib/aggregator-api';
import { formatMergedTableLabel } from '../../../lib/table-utils';
import { isCartLocked, usePOSStore } from '../../../store/pos-store';
import { useRootStore } from '../../../store/root-store';
import { HeldOrdersButton } from '../gaps/HeldOrdersButton';
import { RiderSelect } from '../gaps/RiderSelect';
import { useSendOrder } from '../useSendOrder';
import type { OrderTypeSwitch } from '../types';

const MIN_PAX = 1;
const MAX_PAX = 50;

function AggregatorPicker({ value, disabled, onChange }: { value: string; disabled: boolean; onChange: (name: string) => void }) {
  const [aggregators, setAggregators] = useState<Aggregator[]>([]);
  useEffect(() => {
    getAggregators()
      .then(setAggregators)
      .catch(error => console.error('Failed to fetch aggregators:', error));
  }, []);
  return (
    <Select
      className="h-11"
      aria-label={t('bill_header.aggregator')}
      placeholder={t('bill_header.aggregator')}
      value={value}
      disabled={disabled}
      onValueChange={onChange}
    >
      {aggregators.map(aggregator => (
        <SelectItem key={aggregator.customer} value={aggregator.customer}>
          {aggregator.customer}
        </SelectItem>
      ))}
    </Select>
  );
}

export interface BillHeaderProps {
  className?: string;
  disabled?: boolean;
  /** Waiter of the saved bill; defaults to the one on the table's order. */
  waiter?: string | null;
}

/** Order type (keeping the cart), table, customer or aggregator, pax and waiter. */
export function BillHeader({ className, disabled, waiter }: BillHeaderProps) {
  const store = usePOSStore();
  const user = useRootStore(root => root.user);
  const { isSending } = useSendOrder();
  const [showTables, setShowTables] = useState(false);
  const [pending, setPending] = useState<OrderTypeSwitch | null>(null);
  // Restored when the table dialog is closed without a pick.
  const [previous, setPrevious] = useState<{ type: OrderType; aggregator?: string } | null>(null);

  const { selectedOrderType: type, selectedTable, noOfPax, posProfile, tableOrder } = store;
  const locked = isCartLocked(store);
  const isDisabled = Boolean(disabled) || locked || isSending || store.orderLoading;
  const typeLocked = store.isUpdatingOrder && !posProfile?.edit_order_type;
  const restricted = isUserRestrictedFromTableOrders(user, posProfile);

  const orderWaiter = waiter ?? (tableOrder?.message?.name === store.orderId ? tableOrder?.message?.waiter : null);
  const tableLabel = selectedTable && tableOrder?.message?.restaurant_table
    ? formatMergedTableLabel(tableOrder.message.restaurant_table, tableOrder.message.custom_merged_tables)
    : selectedTable;

  const openTables = () => {
    // Unsent lines of a new order move to the picked table instead of being cleared.
    const state = usePOSStore.getState();
    if (!state.isUpdatingOrder && state.activeOrders.length > 0) {
      usePOSStore.setState({ carryCartToTable: true });
    }
    setShowTables(true);
  };

  const afterSwitch = (next: OrderType) => {
    if (next === DINE_IN && !usePOSStore.getState().selectedTable) openTables();
  };

  const switchType = async (next: OrderType, aggregator?: string) => {
    const before = { type, aggregator: store.selectedAggregator?.customer };
    const result = await usePOSStore.getState()
      .switchOrderTypeKeepingCart(next, aggregator ? { aggregator } : undefined);
    if (result.blocked === 'menu_failed') showToast.error(t('bill_header.menu_failed'));
    if (result.blocked === 'merged') showToast.error(t('errors.merged_bill_locked'));
    if (result.blocked) return;
    if (next !== before.type) setPrevious(before);
    if (result.applied) afterSwitch(next);
    else setPending(result);
  };

  const confirmRemoval = () => {
    if (!pending?.confirm()) showToast.error(t('bill_header.order_changed'));
    else afterSwitch(usePOSStore.getState().selectedOrderType);
    setPending(null);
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
    <div className={cn('flex flex-col gap-2', className)}>
      <div className="flex flex-wrap gap-2" role="group" aria-label={t('bill_header.order_type')}>
        {ORDER_TYPES.map(({ value, icon: Icon }) => {
          const dineInBlocked = value === DINE_IN && restricted;
          const off = isDisabled || dineInBlocked || (typeLocked && value !== type);
          return (
            <Button
              key={value}
              variant="outline"
              aria-pressed={type === value}
              className={cn('h-11 gap-2', type === value && 'border-primary-600 bg-primary-50 text-primary-700')}
              disabled={off}
              title={dineInBlocked
                ? t('errors.dine_in_restricted')
                : typeLocked && value !== type ? t('bill_header.type_locked') : undefined}
              onClick={() => switchType(value)}
            >
              <Icon className="h-4 w-4" />
              {orderTypeLabel(value)}
            </Button>
          );
        })}
      </div>

      {type === DINE_IN && (
        <Button variant="outline" className="h-11 justify-start gap-2" disabled={isDisabled} onClick={openTables}>
          <HandPlatter className="h-4 w-4" />
          {tableLabel || t('bill_header.select_table')}
        </Button>
      )}

      <div className="[&_button]:min-h-11 [&_input]:min-h-11">
        {type === 'Aggregators' ? (
          <AggregatorPicker
            value={store.selectedAggregator?.customer || ''}
            disabled={isDisabled}
            onChange={name => switchType('Aggregators', name)}
          />
        ) : (
          <CustomerPicker value={store.selectedCustomer} onChange={store.setSelectedCustomer} disabled={isDisabled} />
        )}
      </div>

      <div className="flex items-center justify-between gap-2">
        <span className="text-sm font-medium text-gray-700">{t('cart.pax')}</span>
        <div className="flex items-center gap-2">
          <Button
            variant="outline"
            size="icon"
            aria-label={t('bill_header.fewer_guests')}
            disabled={isDisabled || noOfPax <= MIN_PAX}
            onClick={() => store.setNoOfPax(Math.max(MIN_PAX, noOfPax - 1))}
          >
            <Minus className="h-4 w-4" />
          </Button>
          <span className="w-8 text-center tabular-nums">{noOfPax}</span>
          <Button
            variant="outline"
            size="icon"
            aria-label={t('bill_header.more_guests')}
            disabled={isDisabled || noOfPax >= MAX_PAX}
            onClick={() => store.setNoOfPax(Math.min(MAX_PAX, noOfPax + 1))}
          >
            <Plus className="h-4 w-4" />
          </Button>
        </div>
      </div>

      {orderWaiter && (
        <p className="flex items-center gap-2 text-sm text-gray-600">
          <UserCheck className="h-4 w-4" />
          {orderWaiter}
        </p>
      )}

      <RiderSelect />
      <HeldOrdersButton disabled={Boolean(disabled) || isSending} />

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
        onConfirm={confirmRemoval}
      />
    </div>
  );
}
