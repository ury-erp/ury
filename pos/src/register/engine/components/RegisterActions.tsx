import { useEffect } from 'react';
import { formatCurrency } from '@ury/core';
import { FilePlus, Send } from 'lucide-react';
import { Button, ConfirmDialog, Dialog, DialogContent, DialogHeader, DialogTitle, cn } from '@ury/ui';
import { t } from '../../../i18n';
import { formatMergedTableLabel } from '../../../lib/table-utils';
import { usePOSStore } from '../../../store/pos-store';
import { useRegisterActions, useRegisterDialogs, type RegisterActionsOptions } from '../gaps/useRegisterActions';
import { newBill } from '../useBill';
import { payTargetFromSaved } from '../usePayment';
import { PayPanel } from './PayPanel';

export { useRegisterActions };

/** Send, pay and new order. Render once per screen: it owns their dialogs. */
export function RegisterActions({ className, showChange = true, ...options }: RegisterActionsOptions & {
  className?: string;
  /** Off where the screen already shows the change of the last payment. */
  showChange?: boolean;
}) {
  const actions = useRegisterActions(options);
  const { confirmNew, paying } = useRegisterDialogs();
  const saved = usePOSStore(s => s.savedInvoice);
  const lastPayment = usePOSStore(s => s.lastPayment);
  // The dialog stays while the payment runs, so its outcome is seen.
  const closePay = () => {
    if (!usePOSStore.getState().isPaying) useRegisterDialogs.setState({ paying: null });
  };
  // The dialog state outlives the screen: leaving must not reopen it later.
  useEffect(() => () => useRegisterDialogs.setState({ paying: null, confirmNew: false }), []);

  return (
    <div className={cn('flex flex-col gap-2', className)}>
      {actions.payBlockedReason && (
        <p role="status" className="text-sm text-amber-700">{actions.payBlockedReason}</p>
      )}
      {showChange && lastPayment && lastPayment.change > 0 && (
        <p role="status" data-testid="last-change" className="text-lg font-bold text-gray-900">
          {t('register_extras.last_change', { amount: formatCurrency(lastPayment.change) })}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <Button variant="outline" className="h-11 gap-2" disabled={actions.isPaying} onClick={actions.newOrder}>
          <FilePlus className="h-4 w-4" />
          {t('cart.new_order')}
        </Button>
        <Button variant="outline" className="h-11 flex-1 gap-2" disabled={!actions.canSend} onClick={() => actions.send()}>
          <Send className="h-4 w-4" />
          {actions.isSending ? t('payment.processing') : t('register_extras.send')}
        </Button>
        <Button className="h-11 flex-1" disabled={!actions.canPay} onClick={() => actions.pay()}>
          {actions.payLabel}
        </Button>
      </div>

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

      {paying && saved?.name === paying && (
        <Dialog open onOpenChange={closePay}>
          <DialogContent onClose={closePay}>
            <DialogHeader>
              <DialogTitle>{t('payment.title')}</DialogTitle>
            </DialogHeader>
            <div className="max-h-[75vh] overflow-y-auto p-6 pt-0">
              <PayPanel
                target={payTargetFromSaved(
                  saved,
                  saved.table ? formatMergedTableLabel(saved.table, saved.mergedTables) : null,
                )}
                onPaid={({ invoice }) => {
                  closePay();
                  // Another bill may have been opened while this one was being paid.
                  if (usePOSStore.getState().savedInvoice?.name === invoice) newBill({ discard: true });
                }}
              />
            </div>
          </DialogContent>
        </Dialog>
      )}
    </div>
  );
}
