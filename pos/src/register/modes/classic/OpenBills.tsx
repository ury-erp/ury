import { useCallback, useEffect, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { formatCurrency } from '@ury/core';
import { Button, cn } from '@ury/ui';
import { t } from '../../../i18n';
import { useRootStore } from '../../../store/root-store';

const TABS = ['Draft', 'Unbilled'] as const;

/** Open bills from the shared orders store; its status tab is the one the Orders page uses. */
export function useOpenBills(isSending: boolean) {
  const orders = useRootStore(s => s.orders);
  const status = useRootStore(s => s.selectedStatus);
  const loading = useRootStore(s => s.orderLoading);
  const error = useRootStore(s => s.error);
  const [tick, setTick] = useState(0);
  const refresh = useCallback(() => setTick(n => n + 1), []);

  useEffect(() => {
    if (isSending) return;
    const state = useRootStore.getState();
    if (state.orderSearchQuery) state.setOrderSearchQuery('');
    if (TABS.some(tab => tab === state.selectedStatus)) void state.fetchOrders(1);
    else void state.setSelectedStatus('Draft');
  }, [isSending, tick]);

  return {
    orders,
    status,
    loading,
    error,
    refresh,
    setStatus: (next: (typeof TABS)[number]) => void useRootStore.getState().setSelectedStatus(next),
  };
}

export interface OpenBillsProps {
  bills: ReturnType<typeof useOpenBills>;
  current?: string;
  disabled?: boolean;
  onOpen: (name: string) => void;
}

/** One tap recalls a bill. */
export function OpenBills({ bills, current, disabled, onOpen }: OpenBillsProps) {
  return (
    <div className="flex shrink-0 items-center gap-2 border-b border-border bg-white px-2 py-1">
      {TABS.map(tab => (
        <Button
          key={tab}
          variant={bills.status === tab ? 'default' : 'outline'}
          aria-pressed={bills.status === tab}
          className="h-11 shrink-0"
          onClick={() => bills.setStatus(tab)}
        >
          {t(`order_status_types.${tab.toLowerCase()}`)}
        </Button>
      ))}
      <div
        role="group"
        aria-label={t('pos_mode.classic.open_bills')}
        className="flex min-w-0 flex-1 gap-2 overflow-x-auto p-0.5"
      >
        {bills.loading ? (
          <p role="status" className="self-center text-sm text-gray-500">{t('common.loading')}</p>
        ) : bills.error ? (
          <p role="alert" className="self-center text-sm text-red-700">{t('orders.failed_to_load')}</p>
        ) : bills.orders.length === 0 ? (
          <p className="self-center text-sm text-gray-500">{t('pos_mode.classic.no_open_bills')}</p>
        ) : (
          bills.orders.map(order => (
            <Button
              key={order.name}
              variant="outline"
              aria-pressed={current === order.name}
              disabled={disabled}
              className={cn(
                'h-11 shrink-0 flex-col items-start gap-0 px-3 leading-tight',
                current === order.name && 'border-2 border-gray-900 bg-amber-100',
              )}
              onClick={() => onOpen(order.name)}
            >
              <span className="text-sm font-semibold">{order.restaurant_table || order.customer || order.name}</span>
              <span className="text-xs tabular-nums text-gray-600">
                {formatCurrency(order.rounded_total || order.grand_total)}
              </span>
            </Button>
          ))
        )}
      </div>
      <Button
        variant="outline"
        size="icon"
        className="h-11 w-11 shrink-0"
        aria-label={t('common.refresh')}
        onClick={bills.refresh}
      >
        <RefreshCw className="h-4 w-4" />
      </Button>
    </div>
  );
}
