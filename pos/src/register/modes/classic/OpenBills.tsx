import { RefreshCw } from 'lucide-react';
import { formatCurrency } from '@ury/core';
import { Button, Input, cn } from '@ury/ui';
import { orderTypeLabel } from '../../../data/order-types';
import { t } from '../../../i18n';
import { usePOSStore } from '../../../store/pos-store';
import { billTotal, type useOpenBills } from '../../engine/useOpenBills';

export interface OpenBillsProps {
  bills: ReturnType<typeof useOpenBills>;
  current?: string;
  disabled?: boolean;
  onOpen: (name: string) => void;
}

/** Outstanding bills, newest first; one tap recalls one. */
export function OpenBills({ bills, current, disabled, onOpen }: OpenBillsProps) {
  const noRounding = usePOSStore(s => Boolean(s.posProfile?.disable_rounded_total));
  return (
    <div className="flex shrink-0 items-center gap-2 border-b border-border bg-white px-2 py-1">
      <Input
        type="search"
        className="h-11 w-36 shrink-0"
        aria-label={t('pos_mode.classic.search_bills')}
        placeholder={t('pos_mode.classic.search_bills')}
        value={bills.search}
        onChange={event => bills.setSearch(event.target.value)}
      />
      <div
        role="group"
        aria-label={t('pos_mode.classic.open_bills')}
        className="flex min-w-0 flex-1 gap-2 overflow-x-auto p-0.5"
      >
        {bills.error && (
          <p role="alert" className="shrink-0 self-center text-sm text-red-700">{t('orders.failed_to_load')}</p>
        )}
        {bills.bills.length === 0 && !bills.error && (
          <p role="status" className="self-center text-sm text-gray-500">
            {t(bills.loading
              ? 'common.loading'
              : bills.search.trim() ? 'pos_mode.classic.no_match' : 'pos_mode.classic.no_open_bills')}
          </p>
        )}
        {bills.bills.length === 0 && !bills.loading && bills.search.trim() && (
          <Button variant="outline" className="h-11 shrink-0" onClick={() => bills.setSearch('')}>
            {t('pos_mode.classic.clear_search')}
          </Button>
        )}
        {bills.bills.map(order => (
          <Button
            key={order.name}
            variant="outline"
            aria-pressed={current === order.name}
            disabled={disabled}
            title={order.customer}
            className={cn(
              'h-11 shrink-0 flex-col items-start gap-0 px-3 leading-tight',
              current === order.name && 'border-2 border-gray-900 bg-amber-100 hover:border-gray-900 hover:bg-amber-100',
            )}
            onClick={() => onOpen(order.name)}
          >
            <span className="text-sm font-semibold">
              {order.restaurant_table || orderTypeLabel(order.order_type)} #{order.name.slice(-5)}
            </span>
            <span className="flex gap-2 text-xs text-gray-600">
              <span className="max-w-32 truncate">{order.customer}</span>
              <span className="tabular-nums">{formatCurrency(billTotal(order, noRounding))}</span>
            </span>
          </Button>
        ))}
        {bills.hasMore && (
          <Button variant="outline" className="h-11 shrink-0" disabled={bills.loading} onClick={bills.loadMore}>
            {t('pos_mode.classic.load_more')}
          </Button>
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
