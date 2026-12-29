import { cn, showToast } from '@ury/ui';
import { DINE_IN, type OrderType } from '../../../data/order-types';
import { t } from '../../../i18n';
import { isCartDirty, usePOSStore } from '../../../store/pos-store';
import { useOrderTypeSwitch } from '../../engine/useOrderTypeSwitch';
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
  const isPaying = usePOSStore(s => s.isPaying);
  const hasLines = usePOSStore(s => s.activeOrders.some(line => line.quantity > 0));
  const { send } = useSendOrder();
  const { types, current: type, switchTo, openTablePicker, dialogs } = useOrderTypeSwitch({ disabled: isPaying });

  const sendCurrent = async () => {
    const state = usePOSStore.getState();
    // The aggregator is picked in the header before anything can be sent.
    if (state.selectedOrderType === 'Aggregators' && !state.selectedAggregator) return;
    if (!state.activeOrders.some(line => line.quantity > 0)) return;
    if (state.savedInvoice && !isCartDirty(state)) {
      showToast.info(t('pos_mode.classic.nothing_to_send'));
      return;
    }
    await send({ keepOpen: true });
  };

  const tap = (next: OrderType) => {
    if (next !== type) void switchTo(next, { onApplied: () => void sendCurrent() });
    else if (next === DINE_IN && !usePOSStore.getState().selectedTable) openTablePicker();
    else void sendCurrent();
  };

  const reasons = [...new Set(types.map(option => option.reason).filter(Boolean))];

  return (
    <>
      <div role="group" aria-label={t('pos_mode.classic.send_as')} className="grid grid-cols-5 gap-1 px-1 pb-1">
        {types.map(({ value, icon: Icon, label, disabled, reason }) => (
          <button
            key={value}
            type="button"
            aria-pressed={type === value}
            disabled={disabled}
            title={reason}
            className={cn(
              'flex min-h-16 min-w-0 flex-col items-center justify-center gap-0.5 break-words rounded-md px-0.5 py-1 text-center text-[11px] font-bold xl:text-xs leading-tight text-white',
              'focus-visible:outline-none focus-visible:ring-[3px] focus-visible:ring-gray-900 disabled:opacity-40',
              COLOURS[value],
              type === value && 'ring-[3px] ring-inset ring-gray-900',
            )}
            onClick={() => tap(value)}
          >
            <Icon className="h-4 w-4 shrink-0" />
            {label}
            {hasLines && !disabled && <span className="text-xs font-normal">{t('register_extras.send')}</span>}
          </button>
        ))}
      </div>
      {/* Always one row, so the keys do not move when a bill is saved. */}
      <p className="min-h-5 px-2 text-xs text-gray-600">{reasons.join(' ')}</p>
      {dialogs}
    </>
  );
}
