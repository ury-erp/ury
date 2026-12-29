import { formatCurrency } from '@ury/core';
import { t } from '../../../i18n';
import { BillActionDialogs } from '../../engine/components/BillActionDialogs';
import { MoreActions } from '../../engine/components/MoreActions';
import { RegisterActions } from '../../engine/components/RegisterActions';
import { useBill } from '../../engine/useBill';
import { useBillActions, useCartBill } from '../../engine/useBillActions';
import type { UseMenu } from '../../engine/useMenu';
import type { TotalsPreview } from '../../engine/useTotalsPreview';
import { BillTable } from './BillTable';
import { TypeKeys } from './TypeKeys';

export interface BillColumnProps {
  menu: UseMenu;
  preview: TotalsPreview;
  /** A bill action changed what the open bills strip shows. */
  onChanged: () => void;
  onPayRequested: () => void;
}

export function BillColumn({ menu, preview, onChanged, onPayRequested }: BillColumnProps) {
  const bill = useBill();
  const cart = useCartBill();
  const actions = useBillActions(cart.bill, {
    items: cart.items,
    unsent: cart.unsent,
    onPrinted: onChanged,
    onSplit: onChanged,
    onMerged: onChanged,
    onCancelled: onChanged,
    onReduced: onChanged,
    onTransferred: onChanged,
  });

  const taxes = bill.isEstimate ? preview.totalTaxes : bill.taxes;
  const total = bill.isEstimate ? preview.total : bill.total;

  return (
    <section
      aria-label={t('pos_mode.classic.bill')}
      className="flex w-[24rem] shrink-0 flex-col gap-1 overflow-y-auto border-e border-border xl:w-[30rem]"
    >
      <div className="flex items-center gap-2 px-2 pt-1">
        <p className="min-w-0 flex-1 truncate text-sm font-semibold">
          {bill.invoice?.name ?? t('pos_mode.classic.new_bill')}
          {bill.isDirty && bill.isSaved && <span className="ms-2 text-amber-800">{t('pos_mode.classic.unsent')}</span>}
        </p>
        <MoreActions actions={actions} className="shrink-0" />
      </div>

      <BillTable menu={menu} reduce={actions} />

      <div className="flex items-baseline justify-between gap-2 px-2">
        <span className="text-sm text-gray-600">
          {bill.isEstimate && preview.isEstimate
            ? t('register.before_tax')
            : `${t('pos_mode.classic.tax')} ${formatCurrency(taxes)}`}
        </span>
        <span className="text-sm font-semibold">{t('cart.total')}</span>
        <span data-testid="classic-total" className="ms-auto text-2xl font-bold tabular-nums">
          {formatCurrency(total)}
        </span>
      </div>

      <RegisterActions className="shrink-0 px-1" onPay={onPayRequested} />
      <TypeKeys />
      <BillActionDialogs actions={actions} />
    </section>
  );
}
