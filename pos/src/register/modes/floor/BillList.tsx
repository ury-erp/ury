import { formatCurrency, formatInvoiceTime } from '@ury/core';
import { Button, Dialog, DialogContent, DialogHeader, DialogTitle, Spinner } from '@ury/ui';
import { orderTypeLabel, type OrderType } from '../../../data/order-types';
import { t } from '../../../i18n';
import { usePOSStore } from '../../../store/pos-store';
import type { POSInvoice } from '../../../store/slices/orders-slice';
import { useOpenBills } from '../../engine/useOpenBills';
import { useSendOrder } from '../../engine/useSendOrder';

function BillRows({ bills, onOpen }: { bills: POSInvoice[]; onOpen: (name: string) => void }) {
  const unrounded = usePOSStore(s => Boolean(s.posProfile?.disable_rounded_total));
  // A merged bill's amount is worked out once it is open.
  const amount = (bill: POSInvoice) => ('custom_merged_pos_invoice' in bill && bill.custom_merged_pos_invoice
    ? t('bill_merge.merged_bill')
    : formatCurrency(unrounded ? bill.grand_total : bill.rounded_total || bill.grand_total));
  return (
    <ul className="flex flex-col gap-2">
      {bills.map(bill => (
        <li key={bill.name}>
          <Button
            variant="outline"
            data-testid={`bill-${bill.name}`}
            className="h-auto min-h-14 w-full justify-between gap-3 whitespace-normal py-2 text-start"
            onClick={() => onOpen(bill.name)}
          >
            <span className="flex min-w-0 flex-col items-start">
              <span className="break-words font-semibold [overflow-wrap:anywhere]">
                {(bill as { customer_name?: string }).customer_name || bill.customer || bill.name}
              </span>
              <span className="text-xs font-normal text-gray-600">
                {[
                  bill.order_type && orderTypeLabel(bill.order_type as OrderType),
                  bill.posting_time && formatInvoiceTime(bill.posting_time),
                  Number(bill.invoice_printed) === 1 ? t('orders.printed') : t('orders.not_printed'),
                ].filter(Boolean).join(' · ')}
              </span>
            </span>
            <span className="shrink-0 font-semibold tabular-nums">{amount(bill)}</span>
          </Button>
        </li>
      ))}
    </ul>
  );
}

/** Open bills without a table, shown while no bill is open. */
export function CounterBills({ onOpen }: { onOpen: (name: string) => void }) {
  const { isSending } = useSendOrder();
  // Table bills share the list, so ask for more than one screen of them.
  const open = useOpenBills({ pageSize: 30, paused: isSending });
  const bills = open.bills.filter(bill => !bill.restaurant_table);

  const body = () => {
    if (open.error) {
      return (
        <div role="alert" className="flex flex-col items-center gap-3 p-3 text-sm text-red-700">
          <p>{t('floor.bills_failed')}</p>
          <Button variant="outline" className="h-11" onClick={open.refresh}>{t('common.retry')}</Button>
        </div>
      );
    }
    if (open.loading && bills.length === 0) return <Spinner />;
    if (bills.length === 0) return <p className="p-3 text-center text-sm text-gray-500">{t('floor.no_counter_bills')}</p>;
    return <BillRows bills={bills} onOpen={onOpen} />;
  };

  return (
    <aside className="hidden min-h-0 w-80 shrink-0 flex-col border-s border-border bg-white md:flex lg:w-96">
      <p className="border-b border-border p-3 text-sm text-gray-500">{t('floor.pick_table')}</p>
      <h2 className="px-3 pt-3 text-lg font-semibold text-gray-900">{t('floor.counter_bills')}</h2>
      <div className="min-h-0 flex-1 overflow-y-auto p-3">
        {body()}
        {open.hasMore && !open.error && (
          <Button variant="outline" className="mt-2 h-11 w-full" disabled={open.loading} onClick={open.loadMore}>
            {t('bill_merge.load_more')}
          </Button>
        )}
      </div>
    </aside>
  );
}

/** Which of a table's several bills to open. */
export function TableBillsDialog({ table, bills, onOpen, onClose }: {
  table: string;
  bills: POSInvoice[];
  onOpen: (name: string) => void;
  onClose: () => void;
}) {
  return (
    <Dialog open onOpenChange={onClose}>
      <DialogContent onClose={onClose}>
        <DialogHeader>
          <DialogTitle>{t('floor.choose_bill', { table })}</DialogTitle>
        </DialogHeader>
        <div className="max-h-[70vh] overflow-y-auto p-6 pt-0">
          <BillRows bills={bills} onOpen={onOpen} />
        </div>
      </DialogContent>
    </Dialog>
  );
}
