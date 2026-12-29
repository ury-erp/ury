import { useEffect, useRef, useState, type KeyboardEvent } from 'react';
import { formatCurrency } from '@ury/core';
import { Button, Dialog, DialogContent, DialogHeader, DialogTitle, Input, Spinner, cn } from '@ury/ui';
import { orderTypeLabel } from '../../../data/order-types';
import { t } from '../../../i18n';
import { usePOSStore } from '../../../store/pos-store';
import { useOpenBills } from '../../engine/useOpenBills';

export interface OpenBillDialogProps {
  onPick: (name: string) => void;
  onClose: () => void;
}

/** Outstanding bills, picked with the arrows and Enter. */
export function OpenBillDialog({ onPick, onClose }: OpenBillDialogProps) {
  const { bills, hasMore, loading, error, search, setSearch, loadMore } = useOpenBills();
  const noRounding = usePOSStore(s => Boolean(s.posProfile?.disable_rounded_total));
  const [highlight, setHighlight] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);
  const marked = Math.min(highlight, bills.length - 1);

  // The dialog focuses its first control on open; this runs after it.
  useEffect(() => {
    const timer = setTimeout(() => inputRef.current?.focus(), 0);
    return () => clearTimeout(timer);
  }, []);

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      const next = marked + (event.key === 'ArrowDown' ? 1 : -1);
      setHighlight(Math.max(0, Math.min(bills.length - 1, next)));
    } else if (event.key === 'Enter') {
      event.preventDefault();
      if (!event.repeat && !loading && bills[marked]) onPick(bills[marked].name);
    }
  };

  return (
    <Dialog open onOpenChange={onClose}>
      <DialogContent size="2xl" showCloseButton={false}>
        <DialogHeader>
          <DialogTitle>{t('register_keys.open_bill')}</DialogTitle>
        </DialogHeader>
        <div className="space-y-2 p-6 pt-0">
          <Input
            ref={inputRef}
            aria-label={t('register_keys.search_bills')}
            placeholder={t('register_keys.search_bills')}
            className="h-11"
            value={search}
            onChange={event => {
              setSearch(event.target.value);
              setHighlight(0);
            }}
            onKeyDown={onKeyDown}
          />
          {error && <p role="alert" className="text-sm text-red-700">{t('register.open_bill_failed')}</p>}
          <ul className="max-h-[50vh] overflow-y-auto">
            {bills.map((entry, index) => (
              <li key={entry.name}>
                <button
                  type="button"
                  aria-current={index === marked || undefined}
                  ref={node => {
                    if (index === marked) node?.scrollIntoView?.({ block: 'nearest' });
                  }}
                  className={cn(
                    'flex min-h-11 w-full items-center gap-3 border-b border-border px-2 py-1 text-start text-sm',
                    index === marked && 'bg-primary-50 ring-2 ring-inset ring-primary-600',
                  )}
                  onClick={() => onPick(entry.name)}
                >
                  <span className="font-mono">{entry.name}</span>
                  <span className="min-w-0 flex-1 truncate">
                    {[entry.restaurant_table || orderTypeLabel(entry.order_type), entry.customer].filter(Boolean).join(' · ')}
                  </span>
                  <span className="font-semibold tabular-nums">
                    {formatCurrency(noRounding ? entry.grand_total : entry.rounded_total || entry.grand_total)}
                  </span>
                </button>
              </li>
            ))}
          </ul>
          {loading && <Spinner message={t('common.loading')} />}
          {!loading && !error && !bills.length && (
            <p className="text-center text-sm text-gray-500">{t('register_keys.no_bills')}</p>
          )}
          <div className="flex justify-between gap-2">
            {hasMore && !search ? (
              <Button variant="outline" className="h-11" disabled={loading} onClick={loadMore}>
                {t('register_keys.more_bills')}
              </Button>
            ) : <span />}
            <Button variant="ghost" className="h-11" onClick={onClose}>{t('common.cancel')} (Esc)</Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
