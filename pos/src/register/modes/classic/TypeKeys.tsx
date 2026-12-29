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
    await send();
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
              'flex min-h-14 min-w-0 flex-col items-center justify-center gap-0.5 break-words rounded-md px-0.5 text-center text-xs font-bold xl:text-sm leading-tight text-white',
              'focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-gray-900 disabled:opacity-40',
              COLOURS[value],
              type === value && 'ring-4 ring-inset ring-gray-900',
            )}
            onClick={() => tap(value)}
          >
            <Icon className="h-5 w-5" />
            {label}
            {hasLines && <span className="text-xs font-normal">{t('register_extras.send')}</span>}
          </button>
        ))}
      </div>
      {reasons.map(reason => <p key={reason} className="px-2 text-xs text-gray-600">{reason}</p>)}
      {dialogs}
    </>
  );
}
