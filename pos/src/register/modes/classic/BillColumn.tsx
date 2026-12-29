import { useEffect } from 'react';
import { formatCurrency } from '@ury/core';
import { FilePlus, Send } from 'lucide-react';
import { Button, ConfirmDialog } from '@ury/ui';
import { t } from '../../../i18n';
import { usePOSStore } from '../../../store/pos-store';
import { BillActionDialogs } from '../../engine/components/BillActionDialogs';
import { MoreActions } from '../../engine/components/MoreActions';
import { RelatedBills } from '../../engine/components/RelatedBills';
import { useRegisterActions, useRegisterDialogs } from '../../engine/gaps/useRegisterActions';
import { newBill, useBill } from '../../engine/useBill';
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
}

export function BillColumn({ menu, preview, onChanged }: BillColumnProps) {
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

  // Send and New only: the payment strip is the one place to pay.
  const register = useRegisterActions({ keepOpenOnSend: true });
  const confirmNew = useRegisterDialogs(s => s.confirmNew);
  const isPaying = usePOSStore(s => s.isPaying);
  useEffect(() => () => useRegisterDialogs.setState({ confirmNew: false }), []);

  const taxes = bill.isEstimate ? preview.totalTaxes : bill.taxes;
  const total = bill.isEstimate ? preview.total : bill.total;

  return (
    <section
      aria-label={t('pos_mode.classic.bill')}
      className="flex w-[24rem] shrink-0 flex-col gap-1 overflow-y-auto border-e border-border xl:w-[28rem]"
    >
      <div className="flex items-center gap-2 px-2 pt-1">
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-semibold">{bill.invoice?.name ?? t('pos_mode.classic.new_bill')}</p>
          {bill.isDirty && bill.isSaved && (
            <span className="block text-xs font-bold text-amber-800">{t('pos_mode.classic.unsent')}</span>
          )}
        </div>
        <Button variant="outline" className="h-11 shrink-0 gap-2" disabled={isPaying} onClick={register.newOrder}>
          <FilePlus className="h-4 w-4" />
          {t('cart.new_order')}
        </Button>
        <fieldset disabled={isPaying} className="shrink-0">
          <MoreActions actions={actions} />
        </fieldset>
      </div>

      {!isPaying && <RelatedBills className="shrink-0 px-2" />}

      <BillTable menu={menu} reduce={actions} />

      <div className="flex items-center gap-2 px-2">
        <div className="min-w-0 flex-1">
          <div className="flex items-baseline justify-between gap-2">
            <span className="text-sm font-semibold">{t('cart.total')}</span>
            <span data-testid="classic-total" className="text-2xl font-bold tabular-nums">
              {formatCurrency(total)}
            </span>
          </div>
          <p className="text-xs text-gray-600">
            {bill.isEstimate && preview.isEstimate
              ? t('register.before_tax')
              : `${t('pos_mode.classic.tax')} ${formatCurrency(taxes)}`}
          </p>
        </div>
        <Button
          variant="outline"
          className="h-12 w-36 shrink-0 gap-2 border-gray-900 font-bold"
          disabled={!register.canSend}
          onClick={() => void register.send()}
        >
          <Send className="h-4 w-4" />
          {register.isSending ? t('payment.processing') : t('register_extras.send')}
        </Button>
      </div>

      <TypeKeys />
      <BillActionDialogs actions={actions} />
      <ConfirmDialog
        open={confirmNew}
        onOpenChange={open => {
          if (!open) useRegisterDialogs.setState({ confirmNew: false });
        }}
        title={t('register_extras.discard_title')}
        description={t('register_extras.discard_description')}
        cancelLabel={t('common.cancel')}
        confirmLabel={t('register_extras.discard_confirm')}
        confirmVariant="danger"
        onConfirm={() => {
          useRegisterDialogs.setState({ confirmNew: false });
          newBill({ discard: true });
        }}
      />
    </section>
  );
}
