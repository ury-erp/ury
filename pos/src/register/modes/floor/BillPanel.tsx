import { useEffect, useState } from 'react';
import { ChevronDown, Plus, X } from 'lucide-react';
import { formatCurrency } from '@ury/core';
import { Button, Dialog, DialogContent, DialogHeader, DialogTitle, Spinner, cn } from '@ury/ui';
import { orderTypeLabel } from '../../../data/order-types';
import { t } from '../../../i18n';
import { formatMergedTableLabel } from '../../../lib/table-utils';
import { isCartLocked, usePOSStore } from '../../../store/pos-store';
import { BillActionDialogs } from '../../engine/components/BillActionDialogs';
import { BillHeader } from '../../engine/components/BillHeader';
import { BillLines } from '../../engine/components/BillLines';
import { MoreActions } from '../../engine/components/MoreActions';
import { RelatedBills } from '../../engine/components/RelatedBills';
import { PayPanel } from '../../engine/components/PayPanel';
import { RegisterActions } from '../../engine/components/RegisterActions';
import { newBill, useBill } from '../../engine/useBill';
import { useBillActions, useCartBill } from '../../engine/useBillActions';
import type { UseMenu } from '../../engine/useMenu';
import { payTargetFromSaved } from '../../engine/usePayment';
import { useTotalsPreview } from '../../engine/useTotalsPreview';

export interface BillPanelProps {
  menu: UseMenu;
  onClose: () => void;
  /** Absent while the menu is already shown. */
  onAddItems?: () => void;
  onTableActions?: () => void;
  /** Shown instead of the empty-bill text. */
  notice?: React.ReactNode;
}

export function BillPanel({ menu, onClose, onAddItems, onTableActions, notice }: BillPanelProps) {
  const store = usePOSStore();
  const bill = useBill();
  const cartBill = useCartBill();
  const actions = useBillActions(cartBill.bill, cartBill);
  const preview = useTotalsPreview({ enabled: bill.isEstimate });
  const locked = isCartLocked(store);
  const { selectedTable, selectedOrderType, selectedCustomer, noOfPax, savedInvoice } = store;
  // Table bills start with the details folded so the lines have room.
  const [details, setDetails] = useState<boolean | null>(null);
  const showDetails = details ?? (!selectedTable && !savedInvoice);
  useEffect(() => setDetails(null), [savedInvoice?.name]);

  // The pay dialog is the floor's own, so the bill's pay button can give way to it.
  const [payName, setPayName] = useState<string | null>(null);
  const paying = payName !== null && savedInvoice?.name === payName ? savedInvoice : null;
  useEffect(() => {
    if (payName && savedInvoice?.name !== payName) setPayName(null);
  }, [savedInvoice?.name, payName]);
  // The dialog stays while the payment runs, so its outcome is seen.
  const closePay = () => {
    if (!usePOSStore.getState().isPaying) setPayName(null);
  };

  const title = selectedTable
    ? formatMergedTableLabel(selectedTable, savedInvoice?.mergedTables ?? store.tableOrder?.message?.custom_merged_tables)
    : t('floor.counter_order');
  const summary = [
    orderTypeLabel(selectedOrderType),
    selectedCustomer?.name,
    `${t('cart.pax')} ${noOfPax}`,
  ].filter(Boolean).join(' · ');

  const total = bill.isEstimate ? preview.total : bill.total;
  const taxes = bill.isEstimate ? preview.totalTaxes : bill.taxes;
  const beforeTax = bill.isEstimate && preview.isEstimate;

  return (
    <section
      aria-label={title}
      className="flex min-h-0 w-80 shrink-0 flex-col border-s border-border bg-white lg:w-96"
    >
      <div className="flex items-center gap-2 border-b border-border p-2">
        <div className="min-w-0 flex-1">
          <h2 className="truncate text-lg font-semibold text-gray-900">{title}</h2>
          <p className="truncate text-xs text-gray-600">{summary}</p>
        </div>
        <Button
          variant="outline"
          className="h-11 gap-1"
          aria-expanded={showDetails}
          onClick={() => setDetails(!showDetails)}
        >
          {t('floor.details')}
          <ChevronDown className={cn('h-4 w-4', showDetails && 'rotate-180')} />
        </Button>
        <Button
          variant="ghost"
          className="h-11 w-11 p-0"
          aria-label={t('floor.close_bill')}
          disabled={store.isPaying}
          onClick={onClose}
        >
          <X className="h-5 w-5" />
        </Button>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto">
        {/* Hidden rather than removed: it owns the table picker. */}
        <BillHeader className={cn('border-b border-border p-2', !showDetails && 'hidden')} />
        <RelatedBills className="p-2 empty:hidden" />
        {locked && <p role="status" className="bg-amber-50 p-2 text-sm text-amber-800">{t('errors.merged_bill_locked')}</p>}
        {store.orderLoading ? (
          <Spinner message={t('tables.loading_table_order')} />
        ) : (
          <BillLines
            headroom={menu.headroom}
            reduce={actions}
            empty={notice ?? <p className="p-4 text-center text-sm text-gray-500">{t('pos_ui.no_items')}</p>}
          />
        )}
      </div>

      <div className="flex shrink-0 flex-col gap-2 border-t border-border p-2">
        {taxes > 0 && (
          <div className="flex justify-between text-sm text-gray-600">
            <span>{t('order.taxes_charges')}</span>
            <span className="tabular-nums">{formatCurrency(taxes)}</span>
          </div>
        )}
        <div className="flex items-baseline justify-between gap-2">
          <span className="text-sm font-medium text-gray-700">
            {t('cart.total')}
            {beforeTax && total > 0 && <span className="ms-1 text-xs text-gray-500">({t('register.before_tax')})</span>}
          </span>
          <span className="text-xl font-bold tabular-nums" data-testid="floor-total">{formatCurrency(total)}</span>
        </div>
        <div className="flex flex-wrap gap-2">
          {onAddItems && (
            <Button variant="outline" className="h-11 flex-1 gap-2" disabled={locked || store.orderLoading} onClick={onAddItems}>
              <Plus className="h-4 w-4" />
              {t('floor.add_items')}
            </Button>
          )}
          {onTableActions && (
            <Button variant="outline" className="h-11 flex-1" disabled={store.isPaying} onClick={onTableActions}>
              {t('tables.table_actions')}
            </Button>
          )}
          <MoreActions actions={actions} className="flex-1" />
        </div>
        {/* Hidden, not unmounted: it owns its dialogs. The pay panel has the only pay button. */}
        <div hidden={Boolean(paying)}>
          <RegisterActions keepOpenOnSend onPay={target => setPayName(target.invoice)} className="[&>div]:flex-wrap" />
        </div>
        {paying && (
          <Button variant="outline" className="h-11" disabled={store.isPaying} onClick={closePay}>
            {t('register.back_to_order')}
          </Button>
        )}
      </div>

      {paying && (
        <Dialog open onOpenChange={closePay}>
          <DialogContent onClose={closePay}>
            <DialogHeader>
              <DialogTitle>{t('payment.title')}</DialogTitle>
            </DialogHeader>
            <div className="max-h-[75vh] overflow-y-auto p-6 pt-0">
              <PayPanel
                target={payTargetFromSaved(
                  paying,
                  paying.table ? formatMergedTableLabel(paying.table, paying.mergedTables) : null,
                )}
                onPaid={({ invoice }) => {
                  setPayName(null);
                  // Another bill may have been opened while the payment ran.
                  if (usePOSStore.getState().savedInvoice?.name === invoice) newBill({ discard: true });
                }}
              />
            </div>
          </DialogContent>
        </Dialog>
      )}

      <BillActionDialogs actions={actions} />
    </section>
  );
}
