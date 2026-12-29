import { useEffect, useRef, useState } from 'react';
import { ChevronDown, UserPlus } from 'lucide-react';
import { Button, cn } from '@ury/ui';
import { formatCurrency } from '@ury/core';
import { orderTypeLabel } from '../../../data/order-types';
import { t } from '../../../i18n';
import { isCartLocked, usePOSStore } from '../../../store/pos-store';
import { BillActionDialogs } from '../../engine/components/BillActionDialogs';
import { BillHeader, type BillHeaderHandle } from '../../engine/components/BillHeader';
import { BillLines } from '../../engine/components/BillLines';
import { MoreActions } from '../../engine/components/MoreActions';
import { RegisterActions } from '../../engine/components/RegisterActions';
import { RelatedBills } from '../../engine/components/RelatedBills';
import { SELECTED_KEY } from '../../engine/selected';
import { useBill } from '../../engine/useBill';
import { useBillActions, useCartBill } from '../../engine/useBillActions';
import type { UseMenu } from '../../engine/useMenu';
import { useOrderTypeSwitch } from '../../engine/useOrderTypeSwitch';
import type { PaymentTarget } from '../../engine/usePayment';
import { useTotalsPreview } from '../../engine/useTotalsPreview';

export interface BillPanelProps {
  menu: UseMenu;
  detailsOpen: boolean;
  onDetailsOpenChange: (open: boolean) => void;
  onPay: (target: PaymentTarget) => void;
  /** Set while the pay panel is open; the bill then offers only the way back. */
  onBackToOrder?: () => void;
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

export function BillPanel({ menu, detailsOpen, onDetailsOpenChange, onPay, onBackToOrder }: BillPanelProps) {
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
  const isPaying = usePOSStore((s) => s.isPaying);
  const { types, current, switchTo, dialogs } = useOrderTypeSwitch({ disabled: isPaying });
  const header = useRef<BillHeaderHandle>(null);
  const [wantCustomer, setWantCustomer] = useState(false);
  const scroller = useRef<HTMLDivElement>(null);
  const previousCount = useRef(lineCount);

  useEffect(() => {
    // Keep the newest line in view.
    if (lineCount > previousCount.current && scroller.current) {
      scroller.current.scrollTop = scroller.current.scrollHeight;
    }
    // Lines need the room, however they were added.
    if (lineCount > previousCount.current) onDetailsOpenChange(false);
    if (lineCount === 0 && previousCount.current > 0) onDetailsOpenChange(true);
    previousCount.current = lineCount;
  }, [lineCount, onDetailsOpenChange]);

  // A sent or opened bill needs the room for its lines.
  const savedName = usePOSStore((s) => s.savedInvoice?.name);
  useEffect(() => {
    if (savedName) onDetailsOpenChange(false);
  }, [savedName, onDetailsOpenChange]);

  // Focus only once the header is shown.
  useEffect(() => {
    if (!wantCustomer || !detailsOpen) return;
    header.current?.focusCustomer();
    setWantCustomer(false);
  }, [wantCustomer, detailsOpen]);

  const forAggregator = orderType === 'Aggregators';
  const needsCustomer = forAggregator ? !aggregator : !customer;

  const summary = [
    orderTypeLabel(orderType),
    orderType === 'Dine In' ? table || t('bill_header.select_table') : null,
    orderType === 'Aggregators' ? aggregator : customer,
    `${t('cart.pax')} ${pax}`,
  ].filter(Boolean).join(' · ');

  return (
    <aside aria-label={t('register_tiles.bill')} className="flex min-h-0 w-[21rem] shrink-0 flex-col border-s border-border bg-white xl:w-96">
      <div className="flex shrink-0 items-center border-b border-border">
        <Button
          variant="ghost"
          className="h-11 min-w-0 flex-1 justify-between gap-2 rounded-none px-3"
          aria-expanded={detailsOpen}
          aria-label={`${t('register_tiles.order_details')}: ${summary}`}
          onClick={() => onDetailsOpenChange(!detailsOpen)}
        >
          <span className="truncate">{summary}</span>
          <ChevronDown className={cn('h-4 w-4 shrink-0', detailsOpen && 'rotate-180')} />
        </Button>
        {!detailsOpen && needsCustomer && (
          <Button
            variant="outline"
            className="me-2 h-11 shrink-0 gap-1 rounded-full border-amber-400 bg-amber-50 px-3 text-amber-900"
            disabled={locked || loading || isPaying}
            onClick={() => {
              setWantCustomer(true);
              onDetailsOpenChange(true);
            }}
          >
            <UserPlus className="h-4 w-4" />
            {t(forAggregator ? 'bill_header.aggregator' : 'register_tiles.add_customer')}
          </Button>
        )}
      </div>

      <div ref={scroller} className="min-h-0 flex-1 overflow-y-auto">
        {/* Hidden, not unmounted: it owns dialogs and pending order type changes. */}
        <div className={cn('flex flex-col gap-2 border-b border-border p-2', !detailsOpen && 'hidden')}>
          <div className="grid grid-cols-3 gap-1" role="group" aria-label={t('bill_header.order_type')}>
            {types.map(({ value, icon: Icon, label, disabled, reason }) => (
              <Button
                key={value}
                variant="outline"
                aria-pressed={current === value}
                className={cn(
                  'h-12 min-w-0 flex-col gap-0.5 px-0.5 text-xs leading-tight',
                  current === value && SELECTED_KEY,
                )}
                disabled={disabled}
                title={reason ?? label}
                onClick={() => void switchTo(value)}
              >
                <Icon className="h-4 w-4 shrink-0" />
                <span className="max-w-full truncate">{label}</span>
              </Button>
            ))}
          </div>
          <BillHeader ref={header} hideTypes disabled={isPaying} />
        </div>
        {/* A sibling bill must not be opened in the middle of a payment. */}
        <fieldset disabled={isPaying} className="contents">
          <RelatedBills className="p-2" />
        </fieldset>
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
        <MoreActions actions={actions} />
        <Totals />
        {/* Hidden, not unmounted: it owns its dialogs. The pay panel has the only pay button. */}
        <div hidden={Boolean(onBackToOrder)}>
          <RegisterActions keepOpenOnSend onPay={onPay} />
        </div>
        {onBackToOrder && (
          <Button variant="outline" className="h-11" disabled={isPaying} onClick={onBackToOrder}>
            {t('register.back_to_order')}
          </Button>
        )}
      </div>

      <BillActionDialogs actions={actions} />
      {dialogs}
    </aside>
  );
}
