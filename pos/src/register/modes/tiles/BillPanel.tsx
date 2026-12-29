import { useEffect, useRef, useState } from 'react';
import { ChevronDown, MessageSquare } from 'lucide-react';
import { Button, cn } from '@ury/ui';
import { formatCurrency } from '@ury/core';
import CommentDialog from '../../../components/CommentDialog';
import { orderTypeLabel } from '../../../data/order-types';
import { t } from '../../../i18n';
import { isCartLocked, usePOSStore } from '../../../store/pos-store';
import { BillActionDialogs } from '../../engine/components/BillActionDialogs';
import { BillHeader } from '../../engine/components/BillHeader';
import { BillLines } from '../../engine/components/BillLines';
import { MoreActions } from '../../engine/components/MoreActions';
import { RegisterActions } from '../../engine/components/RegisterActions';
import { useBill } from '../../engine/useBill';
import { useBillActions, useCartBill } from '../../engine/useBillActions';
import type { UseMenu } from '../../engine/useMenu';
import type { PaymentTarget } from '../../engine/usePayment';
import { useTotalsPreview } from '../../engine/useTotalsPreview';

export interface BillPanelProps {
  menu: UseMenu;
  detailsOpen: boolean;
  onDetailsOpenChange: (open: boolean) => void;
  onPay: (target: PaymentTarget) => void;
}

/** Server totals for the saved bill, a preview for unsent changes. */
function Totals() {
  const bill = useBill();
  const preview = useTotalsPreview({ enabled: bill.isEstimate });
  const beforeTax = bill.isEstimate && preview.isEstimate && bill.items.length > 0;
  const net = bill.isEstimate ? preview.netTotal : bill.subtotal;
  const tax = bill.isEstimate ? preview.totalTaxes : bill.taxes;
  const total = bill.isEstimate ? preview.total : bill.total;

  return (
    <dl className="text-sm text-gray-600" data-testid="bill-totals">
      {!beforeTax && tax !== 0 && (
        <>
          <div className="flex justify-between"><dt>{t('register_tiles.net')}</dt><dd className="tabular-nums">{formatCurrency(net)}</dd></div>
          <div className="flex justify-between"><dt>{t('order.taxes_charges')}</dt><dd className="tabular-nums">{formatCurrency(tax)}</dd></div>
        </>
      )}
      <div className="flex items-baseline justify-between text-gray-900">
        <dt className="font-semibold">
          {t('cart.total')}
          {beforeTax && <span className="ms-1 text-xs font-normal text-gray-500">{t('register.before_tax')}</span>}
        </dt>
        <dd className="text-xl font-bold tabular-nums">{formatCurrency(total)}</dd>
      </div>
    </dl>
  );
}

export function BillPanel({ menu, detailsOpen, onDetailsOpenChange, onPay }: BillPanelProps) {
  const cartBill = useCartBill();
  const actions = useBillActions(cartBill.bill, cartBill);
  const locked = usePOSStore(isCartLocked);
  const loading = usePOSStore((s) => s.orderLoading);
  const lineCount = usePOSStore((s) => s.activeOrders.length);
  const orderType = usePOSStore((s) => s.selectedOrderType);
  const table = usePOSStore((s) => s.selectedTable);
  const customer = usePOSStore((s) => s.selectedCustomer?.name);
  const aggregator = usePOSStore((s) => s.selectedAggregator?.customer);
  const pax = usePOSStore((s) => s.noOfPax);
  const orderComment = usePOSStore((s) => s.orderComment);
  const [commenting, setCommenting] = useState(false);
  const scroller = useRef<HTMLDivElement>(null);
  const previousCount = useRef(lineCount);

  useEffect(() => {
    // Keep the newest line in view.
    if (lineCount > previousCount.current && scroller.current) {
      scroller.current.scrollTop = scroller.current.scrollHeight;
    }
    if (lineCount === 0 && previousCount.current > 0) onDetailsOpenChange(true);
    previousCount.current = lineCount;
  }, [lineCount, onDetailsOpenChange]);

  const summary = [
    orderTypeLabel(orderType),
    orderType === 'Dine In' ? table || t('bill_header.select_table') : null,
    orderType === 'Aggregators' ? aggregator : customer,
    `${t('cart.pax')} ${pax}`,
  ].filter(Boolean).join(' · ');

  return (
    <aside aria-label={t('register_tiles.bill')} className="flex min-h-0 w-[21rem] shrink-0 flex-col border-s border-border bg-white xl:w-96">
      <Button
        variant="ghost"
        className="h-11 shrink-0 justify-between gap-2 rounded-none border-b border-border px-3"
        aria-expanded={detailsOpen}
        aria-label={`${t('register_tiles.order_details')}: ${summary}`}
        onClick={() => onDetailsOpenChange(!detailsOpen)}
      >
        <span className="truncate">{summary}</span>
        <ChevronDown className={cn('h-4 w-4', detailsOpen && 'rotate-180')} />
      </Button>

      <div ref={scroller} className="min-h-0 flex-1 overflow-y-auto">
        {/* Hidden, not unmounted: it owns dialogs and pending order type changes. */}
        <BillHeader className={cn('border-b border-border p-2', !detailsOpen && 'hidden')} />
        {locked && <p role="status" className="bg-amber-50 p-2 text-sm text-amber-800">{t('errors.merged_bill_locked')}</p>}
        {loading ? (
          <p role="status" className="p-4 text-center text-sm text-gray-500">{t('cart.loading_order')}</p>
        ) : (
          <BillLines
            headroom={menu.headroom}
            reduce={actions}
            empty={
              <div className="p-4 text-center">
                <p className="font-medium text-gray-700">{t('cart.empty_title')}</p>
                <p className="text-sm text-gray-500">{t('cart.empty_subtitle')}</p>
              </div>
            }
          />
        )}
      </div>

      <div className="flex shrink-0 flex-col gap-2 border-t border-border p-2">
        <div className="flex gap-2">
          <Button variant="outline" className="h-11 flex-1 gap-2" disabled={locked || loading} onClick={() => setCommenting(true)}>
            <MessageSquare className={cn('h-4 w-4', orderComment && 'text-blue-600')} />
            {t(orderComment ? 'cart.edit_comment' : 'cart.add_comment')}
          </Button>
          <MoreActions actions={actions} className="flex-1" />
        </div>
        <Totals />
        <RegisterActions keepOpenOnSend onPay={onPay} />
      </div>

      <BillActionDialogs actions={actions} />
      {commenting && (
        <CommentDialog
          isOpen
          initialComment={orderComment}
          onClose={() => setCommenting(false)}
          onSave={(comment) => usePOSStore.getState().setOrderComment(comment)}
        />
      )}
    </aside>
  );
}
