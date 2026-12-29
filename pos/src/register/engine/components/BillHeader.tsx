import { useEffect, useImperativeHandle, useRef, useState, type Ref } from 'react';
import { HandPlatter, MessageSquare, Minus, Plus, UserCheck } from 'lucide-react';
import { Button, Select, SelectItem, cn } from '@ury/ui';
import CommentDialog from '../../../components/CommentDialog';
import { CustomerPicker } from '../../../components/CustomerPicker';
import { DINE_IN } from '../../../data/order-types';
import { t } from '../../../i18n';
import { getAggregators, type Aggregator } from '../../../lib/aggregator-api';
import { formatMergedTableLabel } from '../../../lib/table-utils';
import { isCartLocked, usePOSStore } from '../../../store/pos-store';
import { HeldOrdersButton } from '../gaps/HeldOrdersButton';
import { RiderSelect } from '../gaps/RiderSelect';
import { useOrderTypeSwitch } from '../useOrderTypeSwitch';
import { SELECTED_KEY } from '../selected';
import { useSendOrder } from '../useSendOrder';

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
      className="h-11 [&>select]:h-11"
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

/** Lets a mode drive the header from hot keys. */
export interface BillHeaderHandle {
  focusType: () => void;
  openTable: () => void;
  focusCustomer: () => void;
  openHeld: () => void;
}

export interface BillHeaderProps {
  className?: string;
  disabled?: boolean;
  /** Waiter of the saved bill; defaults to the one on the table's order. */
  waiter?: string | null;
  /** For a mode with its own order type keys. */
  hideTypes?: boolean;
  ref?: Ref<BillHeaderHandle>;
}

/** Order type (keeping the cart), table, customer or aggregator, pax, waiter and order note. */
export function BillHeader({ className, disabled, waiter, hideTypes, ref }: BillHeaderProps) {
  const store = usePOSStore();
  const { isSending } = useSendOrder();
  const { types, current: type, switchTo, openTablePicker, dialogs } = useOrderTypeSwitch({ disabled });
  const [noting, setNoting] = useState(false);
  const typesRef = useRef<HTMLDivElement>(null);
  const customerRef = useRef<HTMLDivElement>(null);
  const heldRef = useRef<HTMLDivElement>(null);

  const { selectedTable, noOfPax, tableOrder, orderComment } = store;
  const isDisabled = Boolean(disabled) || isCartLocked(store) || isSending || store.orderLoading;

  const orderWaiter = waiter ?? (tableOrder?.message?.name === store.orderId ? tableOrder?.message?.waiter : null);
  const tableLabel = selectedTable && tableOrder?.message?.restaurant_table
    ? formatMergedTableLabel(tableOrder.message.restaurant_table, tableOrder.message.custom_merged_tables)
    : selectedTable;

  useImperativeHandle(ref, () => ({
    focusType: () => typesRef.current?.querySelector<HTMLElement>('[aria-pressed="true"]')?.focus(),
    openTable: openTablePicker,
    // A search field, the aggregator list, or "change" once a customer is chosen.
    focusCustomer: () => (customerRef.current?.querySelector<HTMLElement>('input, select')
      ?? customerRef.current?.querySelector<HTMLElement>('button'))?.focus(),
    // The list button is the last one the held-orders control shows.
    openHeld: () => heldRef.current?.querySelector<HTMLButtonElement>('button:last-of-type')?.click(),
  }));

  return (
    <div className={cn('flex flex-col gap-2', className)}>
      {!hideTypes && (
        <div ref={typesRef} className="grid grid-cols-3 gap-1" role="group" aria-label={t('bill_header.order_type')}>
          {types.map(({ value, icon: Icon, label, disabled: off, reason }) => (
            <Button
              key={value}
              variant="outline"
              aria-pressed={type === value}
              className={cn('h-12 min-w-0 flex-col gap-0.5 px-0.5 text-xs leading-tight', type === value && SELECTED_KEY)}
              disabled={off}
              title={reason}
              onClick={() => void switchTo(value)}
            >
              <Icon className="h-4 w-4 shrink-0" />
              {label}
            </Button>
          ))}
        </div>
      )}

      <div ref={heldRef} className="empty:hidden">
        <HeldOrdersButton disabled={Boolean(disabled) || isSending} />
      </div>

      {type === DINE_IN && (
        <Button variant="outline" className="h-11 justify-start gap-2" disabled={isDisabled} onClick={openTablePicker}>
          <HandPlatter className="h-4 w-4" />
          {tableLabel || t('bill_header.select_table')}
        </Button>
      )}

      <div ref={customerRef} data-part="customer" className="[&_button]:min-h-11 [&_input]:min-h-11">
        {type === 'Aggregators' ? (
          <AggregatorPicker
            value={store.selectedAggregator?.customer || ''}
            disabled={isDisabled}
            onChange={name => void switchTo('Aggregators', { aggregator: name })}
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

      <Button
        variant="outline"
        className="h-11 justify-start gap-2"
        disabled={isDisabled}
        onClick={() => setNoting(true)}
      >
        <MessageSquare className={cn('h-4 w-4', orderComment && 'text-blue-600')} />
        {t(orderComment ? 'cart.edit_comment' : 'cart.add_comment')}
      </Button>
      {orderComment && <p className="break-words text-sm italic text-gray-500">{orderComment}</p>}

      <RiderSelect />

      {dialogs}
      {noting && (
        <CommentDialog
          isOpen
          initialComment={orderComment}
          onClose={() => setNoting(false)}
          onSave={comment => usePOSStore.getState().setOrderComment(comment)}
        />
      )}
    </div>
  );
}
