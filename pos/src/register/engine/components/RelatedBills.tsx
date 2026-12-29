import { useEffect, useState } from 'react';
import { Badge, ConfirmDialog, cn, showToast } from '@ury/ui';
import MergedBillPanel from '../../../components/MergedBillPanel';
import SplitGroupPanel from '../../../components/SplitGroupPanel';
import { t } from '../../../i18n';
import { getPrintWarningState } from '../../../lib/invoice-print-warning';
import { fetchInvoiceByName } from '../../../lib/order-api';
import { usePOSStore } from '../../../store/pos-store';
import type { SavedInvoice } from '../types';
import { useBill } from '../useBill';

/** How long a printed, unpaid bill has been waiting, once past the profile's warning time. */
function PrintWarning({ invoice, minutes }: { invoice: SavedInvoice; minutes: number }) {
  const [printedAt, setPrintedAt] = useState<string | null>(null);
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    let cancelled = false;
    setPrintedAt(null);
    fetchInvoiceByName(invoice.name)
      .then(doc => {
        const time = (doc as { custom_printing_time?: string | null })?.custom_printing_time;
        if (!cancelled) setPrintedAt(time ?? null);
      })
      .catch(error => console.error('Failed to fetch the print time:', error));
    const timer = window.setInterval(() => setNow(Date.now()), 30_000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [invoice.name, invoice.modified]);

  const warning = getPrintWarningState(
    { invoice_printed: 1, status: invoice.status, custom_printing_time: printedAt },
    minutes,
    now,
  );
  if (!warning.exceeded) return null;
  return (
    <Badge variant="outline" role="status" className="self-start border-red-500 bg-red-50 text-red-600">
      {t('register.print_waiting', { time: warning.elapsedLabel })}
    </Badge>
  );
}

/** Split siblings, merged partner and print-time warning of the bill in the cart. */
export function RelatedBills({ className }: { className?: string }) {
  const { invoice, openBill } = useBill();
  const minutes = Number(usePOSStore(s => s.posProfile?.custom_invoice_warning_time) || 0);
  const [recall, setRecall] = useState<string | null>(null);

  if (!invoice) return null;
  const split = Boolean(invoice.splitGroup || invoice.splitFrom);
  const warn = invoice.printed && minutes > 0;
  if (!split && !invoice.mergedInvoice && !warn) return null;

  const open = async (name: string, discard = false) => {
    const result = await openBill(name, { discard });
    if (result === 'dirty') setRecall(name);
    else if (result === 'failed') showToast.error(t('register.open_bill_failed'));
  };

  return (
    // The panels bring their own bottom margin for the Orders page.
    <div className={cn('flex flex-col gap-2 [&>div]:mb-0', className)} data-testid="related-bills">
      {warn && <PrintWarning invoice={invoice} minutes={minutes} />}
      {split && (
        <SplitGroupPanel
          compact
          key={`${invoice.name}:${invoice.modified}`}
          invoiceName={invoice.name}
          onOpenInvoice={sibling => {
            // A paid bill must not be loaded for editing.
            if (sibling.docstatus === 1) showToast.info(t('register.bill_already_paid'));
            else void open(sibling.name);
          }}
        />
      )}
      {invoice.mergedInvoice && (
        <MergedBillPanel
          compact
          order={{
            name: invoice.name,
            custom_merged_pos_invoice: invoice.mergedInvoice,
            custom_merged_total: invoice.mergedTotal,
            // 0 when the profile disables rounding.
            rounded_total: invoice.roundedTotal || invoice.grandTotal,
          }}
          onOpenSecondary={name => void open(name)}
        />
      )}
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

export default RelatedBills;
