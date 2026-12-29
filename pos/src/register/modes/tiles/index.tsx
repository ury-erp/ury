import { useEffect, useState } from 'react';
import { ArrowLeft } from 'lucide-react';
import { Button, cn } from '@ury/ui';
import { t } from '../../../i18n';
import { formatMergedTableLabel } from '../../../lib/table-utils';
import { usePOSStore } from '../../../store/pos-store';
import { PayPanel } from '../../engine/components/PayPanel';
import { newBill } from '../../engine/useBill';
import { useMenu } from '../../engine/useMenu';
import { payTargetFromSaved } from '../../engine/usePayment';
import { BillPanel } from './BillPanel';
import { MenuPane } from './MenuPane';

/** Tile grid on the left, the bill always on the right; payment slides over the grid. */
export default function TilesMode() {
  const menu = useMenu();
  const saved = usePOSStore((s) => s.savedInvoice);
  const isPaying = usePOSStore((s) => s.isPaying);
  const [detailsOpen, setDetailsOpen] = useState(() => usePOSStore.getState().activeOrders.length === 0);
  const [payingName, setPayingName] = useState<string | null>(null);
  // Follows the saved bill, and closes by itself when another bill is loaded.
  const paying = payingName !== null && saved?.name === payingName ? saved : null;
  // Once another bill is loaded the request is dropped, so coming back does not reopen it.
  useEffect(() => {
    if (payingName && saved?.name !== payingName) setPayingName(null);
  }, [saved?.name, payingName]);

  return (
    <div data-testid="mode-tiles" className="flex min-h-0 w-full flex-1">
      <div className="relative min-w-0 flex-1 overflow-hidden bg-gray-50">
        {/* `invisible` also takes the covered tiles out of the tab order. */}
        <div className={cn('flex h-full min-h-0 flex-col gap-2 p-2', paying && 'invisible')}>
          <MenuPane menu={menu} onAdded={() => setDetailsOpen(false)} />
        </div>
        {paying && (
          <section
            aria-label={t('payment.title')}
            className="absolute inset-0 z-20 overflow-y-auto bg-white p-3 animate-overlay-in"
          >
            <div className="mx-auto flex max-w-lg flex-col gap-3 [&_button]:min-h-11 [&_input]:min-h-11">
              <Button
                autoFocus
                variant="outline"
                className="self-start gap-2"
                disabled={isPaying}
                onClick={() => setPayingName(null)}
              >
                <ArrowLeft className="h-4 w-4 rtl:rotate-180" />
                {t('register_tiles.back_to_menu')}
              </Button>
              <PayPanel
                target={payTargetFromSaved(
                  paying,
                  paying.table ? formatMergedTableLabel(paying.table, paying.mergedTables) : null,
                )}
                onPaid={({ invoice }) => {
                  setPayingName(null);
                  // Another bill may have been opened while the payment ran.
                  if (usePOSStore.getState().savedInvoice?.name === invoice) newBill({ discard: true });
                }}
              />
            </div>
          </section>
        )}
      </div>
      <BillPanel
        menu={menu}
        detailsOpen={detailsOpen}
        onDetailsOpenChange={setDetailsOpen}
        onPay={(target) => setPayingName(target.invoice)}
        onBackToOrder={paying ? () => setPayingName(null) : undefined}
      />
    </div>
  );
}
