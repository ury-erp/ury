import { useEffect, useRef, useState } from 'react';
import { ConfirmDialog, showToast } from '@ury/ui';
import { t } from '../../../i18n';
import { usePOSStore } from '../../../store/pos-store';
import { BillHeader } from '../../engine/components/BillHeader';
import { useBill } from '../../engine/useBill';
import { useMenu } from '../../engine/useMenu';
import { useOpenBills } from '../../engine/useOpenBills';
import { useSendOrder } from '../../engine/useSendOrder';
import { useTotalsPreview } from '../../engine/useTotalsPreview';
import { BillColumn } from './BillColumn';
import { ItemKeys } from './ItemKeys';
import { OpenBills } from './OpenBills';
import { PaymentStrip } from './PaymentStrip';

/** Everything on one screen: bill at the start, items in the middle, courses at the end, payment below. */
export default function ClassicMode() {
  const menu = useMenu();
  const bill = useBill();
  const { isSending } = useSendOrder();
  // One preview for the bill total and the payment strip.
  const preview = useTotalsPreview({ enabled: bill.isEstimate });
  const bills = useOpenBills({ paused: isSending, newestFirst: true });
  // Nothing may replace or close the bill while it is being paid.
  const isPaying = usePOSStore(s => s.isPaying);
  const fetchPaymentModes = usePOSStore(s => s.fetchPaymentModes);
  const [recall, setRecall] = useState<string | null>(null);
  const [change, setChange] = useState(0);
  const opening = useRef(false);

  useEffect(() => {
    fetchPaymentModes();
  }, [fetchPaymentModes]);

  const open = async (name: string, discard = false) => {
    if (opening.current) return;
    opening.current = true;
    try {
      const result = await bill.openBill(name, { discard });
      if (result === 'dirty') setRecall(name);
      else if (result === 'failed') showToast.error(t('pos_mode.classic.open_failed'));
      else {
        setChange(0);
        // A leftover search would hide the other open bills.
        if (bills.search) bills.setSearch('');
      }
    } finally {
      opening.current = false;
    }
  };

  return (
    <div data-testid="mode-classic" className="flex h-full min-h-0 w-full min-w-0 flex-1 flex-col bg-gray-100">
      <OpenBills bills={bills} current={bill.invoice?.name} disabled={isSending || isPaying} onOpen={name => void open(name)} />

      {/* The large keys below the bill replace the header's type buttons. */}
      <BillHeader
        hideTypes
        disabled={isPaying}
        className="shrink-0 flex-row flex-wrap items-center min-h-[4.5rem] gap-3 border-b border-border bg-white px-2 py-1 [&>[data-part=customer]]:w-64 [&>[data-part=rider]]:w-72"
      />

      <div className="flex min-h-0 flex-1">
        <BillColumn menu={menu} preview={preview} onChanged={bills.refresh} />
        <ItemKeys menu={menu} />
      </div>

      <PaymentStrip
        amount={bill.isEstimate ? preview.total : bill.total}
        beforeTax={bill.isEstimate && preview.isEstimate}
        change={change}
        onStart={() => setChange(0)}
        onPaid={value => {
          setChange(value);
          bills.refresh();
        }}
      />

      <ConfirmDialog
        open={recall !== null}
        onOpenChange={next => {
          if (!next) setRecall(null);
        }}
        title={t('register_extras.discard_title')}
        description={t('register_extras.discard_description')}
        cancelLabel={t('common.cancel')}
        confirmLabel={t('register_extras.discard_confirm')}
        confirmVariant="danger"
        onConfirm={() => {
          const name = recall;
          setRecall(null);
          if (name) void open(name, true);
        }}
      />
    </div>
  );
}
