import { useCallback, useEffect, useState } from 'react';
import { call, formatCurrency } from '@ury/core';
import { KpiStrip, type KpiItemProps, DataTable, type DataTableColumn, PageHeader } from '@ury/ui';
import { DateRangeFilter, type DateRangeValue } from '../../components/reports/DateRangeFilter';
import { toApiDate } from '../../lib/reportDate';
import { startOfMonth, endOfDay } from 'date-fns';
import { __ } from '../../i18n';
import { getErrorMessage } from '../../lib/errorMessage';

interface PurchaseItemRow {
  item_code: string;
  item_name: string;
  qty: number;
  avg_rate: number;
  amount: number;
  purchase_count: number;
  supplier_count: number;
}

interface ItemWisePurchaseHistoryData {
  items: PurchaseItemRow[];
  summary: { total_qty: number; total_amount: number };
}

const columns: DataTableColumn<PurchaseItemRow>[] = [
  { key: 'item_name', header: __('Item') },
  { key: 'qty', header: __('Qty Purchased'), align: 'right' },
  { key: 'avg_rate', header: __('Avg Rate'), render: (r) => formatCurrency(r.avg_rate), align: 'right' },
  { key: 'amount', header: __('Total Spend'), render: (r) => formatCurrency(r.amount), align: 'right' },
  { key: 'purchase_count', header: __('Purchases'), align: 'right' },
  { key: 'supplier_count', header: __('Suppliers'), align: 'right' },
];

/**
 * Purchase Invoice has no `branch` field (the same data-model fact that
 * makes Completed Work Orders company-wide), so this report is inherently
 * company-wide: no branch is sent and the header says so rather than
 * letting the global branch selector imply a scope that does not exist.
 */
export function ItemWisePurchaseHistory() {
  const [range, setRange] = useState<DateRangeValue>(() => ({
    from: startOfMonth(new Date()),
    to: endOfDay(new Date()),
  }));
  const [data, setData] = useState<ItemWisePurchaseHistoryData | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const fetchData = useCallback(async () => {
    setIsLoading(true);
    try {
      setError(null);
      const res = await call<{ message: ItemWisePurchaseHistoryData }>(
        'ury.ury.report_api.items.get_item_wise_purchase_history',
        { start_date: toApiDate(range.from), end_date: toApiDate(range.to) },
      );
      setData(res.message ?? (res as unknown as ItemWisePurchaseHistoryData));
    } catch (err) {
      setError(getErrorMessage(err, __('Failed to load report data.')));
    } finally {
      setIsLoading(false);
    }
  }, [range]);

  useEffect(() => {
    fetchData();
  }, [fetchData]);

  return (
    <div className="space-y-6">
      <PageHeader
        title={__('Item-wise Purchase History')}
        description={__('Procurement by item · Company-wide (Purchase Invoice has no branch field)')}
        actions={<DateRangeFilter value={range} onChange={setRange} />}
      />

      {error && (
        <div className="rounded-md border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          {error}
        </div>
      )}

      {data && (
        <KpiStrip
          items={[
            { label: __('Total Qty Purchased'), value: data.summary.total_qty },
            { label: __('Total Spend'), value: formatCurrency(data.summary.total_amount) },
          ] satisfies KpiItemProps[]}
        />
      )}

      <DataTable
        columns={columns}
        rows={data?.items ?? []}
        isLoading={isLoading}
        emptyMessage={__('No purchase records in this range — Purchase Invoices are created via standard ERPNext Desk, not a URY-specific workflow, so this may legitimately be sparse.')}
      />
    </div>
  );
}
