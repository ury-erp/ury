import { useEffect, useState } from 'react';
import { usePOSStore } from '../store/pos-store';
import { ConfirmDialog, Select, SelectItem, showToast } from '@ury/ui';
import { t } from '../i18n';
import type { OrderTypeSwitch } from '../register/engine/types';
import { getAggregators, type Aggregator } from '../lib/aggregator-api';

interface AggregatorSelectProps {
  disabled?: boolean;
}

export function AggregatorSelect({ disabled }: AggregatorSelectProps) {
  const {
    selectedAggregator,
    setSelectedAggregator,
    fetchAggregatorMenu,
    switchOrderTypeKeepingCart,
    activeOrders,
    savedInvoice,
    isSending,
  } = usePOSStore();
  const [pending, setPending] = useState<OrderTypeSwitch | null>(null);
  const [aggregators, setAggregators] = useState<Aggregator[]>([]);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    const fetchAggregatorsList = async () => {
      setLoading(true);
      try {
        const data = await getAggregators();
        setAggregators(data);
      } catch (error) {
        console.error('Failed to fetch aggregators:', error);
      } finally {
        setLoading(false);
      }
    };

    fetchAggregatorsList();
  }, []);

  const handleAggregatorChange = async (value: string) => {
    const aggregator = aggregators.find(a => a.customer === value);
    // Lines already in the cart must be priced from the picked aggregator's menu.
    if (aggregator && activeOrders?.length) {
      const result = await switchOrderTypeKeepingCart('Aggregators', { aggregator: aggregator.customer });
      if (result.blocked === 'menu_failed') showToast.error(t('bill_header.menu_failed'));
      else if (result.blocked === 'merged') showToast.error(t('errors.merged_bill_locked'));
      else if (result.removed.length > 0) setPending(result);
      return;
    }
    setSelectedAggregator(aggregator || null);
    
    if (aggregator) {
      await fetchAggregatorMenu(aggregator.customer);
    }
  };

  return (
    <div>
      <Select
        value={selectedAggregator?.customer || ''}
        onValueChange={handleAggregatorChange}
        disabled={disabled || loading || isSending || Boolean(savedInvoice?.mergedInvoice)}
        placeholder={loading ? 'Loading aggregators...' : 'Select an aggregator'}
      >
        {aggregators.map((aggregator) => (
          <SelectItem 
            key={aggregator.customer} 
            value={aggregator.customer}
            className="capitalize"
          >
            {aggregator.customer}
          </SelectItem>
        ))}
      </Select>
      {pending && (
        <ConfirmDialog
          open
          onOpenChange={open => {
            if (!open) setPending(null);
          }}
          title={t('bill_header.remove_title')}
          description={t('bill_header.remove_description', {
            items: pending.removed.map(line => line.name).join(', '),
          })}
          cancelLabel={t('common.cancel')}
          confirmLabel={t('bill_header.remove_confirm')}
          confirmVariant="danger"
          onConfirm={() => {
            if (!pending.confirm()) showToast.error(t('bill_header.order_changed'));
            setPending(null);
          }}
        />
      )}
    </div>
  );
} 