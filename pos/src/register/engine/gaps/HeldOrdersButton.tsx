import { useState } from 'react';
import { PauseCircle, Trash2 } from 'lucide-react';
import { formatCurrency } from '@ury/core';
import { Button, ConfirmDialog, Dialog, DialogContent, DialogHeader, DialogTitle, showToast } from '@ury/ui';
import { orderTypeLabel } from '../../../data/order-types';
import { t } from '../../../i18n';
import { MAX_HELD, useHeldOrders, type RetrieveResult } from './held-orders';

/** Hold the unsent order, and bring held ones back. Hidden until there is something to do. */
export function HeldOrdersButton({ disabled }: { disabled?: boolean }) {
  const { orders, canHold, hold, retrieve, remove } = useHeldOrders();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [confirmId, setConfirmId] = useState<string | null>(null);
  const [deleteId, setDeleteId] = useState<string | null>(null);
  const [notice, setNotice] = useState<RetrieveResult | null>(null);

  if (!canHold && orders.length === 0 && !notice) return null;

  const onHold = () => {
    const outcome = hold();
    if (outcome === 'held') showToast.success(t('register_extras.held_saved'));
    if (outcome === 'full') showToast.error(t('register_extras.held_full', { max: MAX_HELD }));
    if (outcome === 'failed') showToast.error(t('register_extras.held_failed'));
  };

  const onRetrieve = async (id: string, discard = false) => {
    setBusy(true);
    const outcome = await retrieve(id, { discard });
    setBusy(false);
    if (outcome.status === 'dirty') {
      setConfirmId(id);
      return;
    }
    if (outcome.status === 'failed' || outcome.status === 'unavailable') {
      showToast.error(t(`register_extras.${outcome.status === 'failed' ? 'retrieve_failed' : 'unavailable'}`));
      return;
    }
    setOpen(false);
    if (outcome.removed.length || outcome.repriced.length || outcome.addedTo) setNotice(outcome);
  };

  return (
    <>
      <div className="flex flex-wrap gap-2">
        {canHold && (
          <Button variant="outline" className="h-11 gap-2" disabled={disabled} onClick={onHold}>
            <PauseCircle className="h-4 w-4" />
            {t('register_extras.hold')}
          </Button>
        )}
        {orders.length > 0 && (
          <Button variant="outline" className="h-11" disabled={disabled} onClick={() => setOpen(true)}>
            {t('register_extras.held_count', { count: orders.length })}
          </Button>
        )}
      </div>

      {open && (
        <Dialog open onOpenChange={setOpen}>
          <DialogContent onClose={() => setOpen(false)}>
            <DialogHeader>
              <DialogTitle>{t('register_extras.held_title')}</DialogTitle>
            </DialogHeader>
            <div className="flex max-h-96 flex-col gap-2 overflow-y-auto p-6 pt-0">
              <p className="text-sm text-gray-500">{t('register_extras.this_device_only')}</p>
              {orders.map(order => (
                <div key={order.id} data-testid="held-order" className="flex items-center gap-2 border-b border-border pb-2">
                  <div className="min-w-0 flex-1 text-sm">
                    <p className="font-medium text-gray-900">
                      {[orderTypeLabel(order.orderType), order.table, order.aggregator?.customer ?? order.customer?.name]
                        .filter(Boolean)
                        .join(' · ')}
                    </p>
                    <p className="truncate text-gray-500">
                      {new Date(order.at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
                      {' · '}
                      {order.lines.map(line => `${line.quantity} × ${line.name}`).join(', ')}
                    </p>
                  </div>
                  <Button className="h-11" disabled={busy} onClick={() => onRetrieve(order.id)}>
                    {t('register_extras.retrieve')}
                  </Button>
                  <Button
                    variant="ghost"
                    size="icon"
                    className="h-11 w-11 text-red-500"
                    aria-label={t('register_extras.delete_held')}
                    disabled={busy}
                    onClick={() => setDeleteId(order.id)}
                  >
                    <Trash2 className="h-4 w-4" />
                  </Button>
                </div>
              ))}
            </div>
          </DialogContent>
        </Dialog>
      )}

      <ConfirmDialog
        open={confirmId !== null}
        onOpenChange={next => {
          if (!next) setConfirmId(null);
        }}
        title={t('register_extras.discard_title')}
        description={t('register_extras.discard_description')}
        cancelLabel={t('common.cancel')}
        confirmLabel={t('register_extras.discard_confirm')}
        confirmVariant="danger"
        onConfirm={() => {
          const id = confirmId;
          setConfirmId(null);
          if (id) void onRetrieve(id, true);
        }}
      />
      <ConfirmDialog
        open={deleteId !== null}
        onOpenChange={next => {
          if (!next) setDeleteId(null);
        }}
        title={t('register_extras.delete_held')}
        description={t('register_extras.delete_held_description')}
        cancelLabel={t('common.cancel')}
        confirmLabel={t('register_extras.delete_held')}
        confirmVariant="danger"
        onConfirm={() => {
          if (deleteId) remove(deleteId);
          setDeleteId(null);
        }}
      />

      {notice && (
        <Dialog open onOpenChange={() => setNotice(null)}>
          <DialogContent onClose={() => setNotice(null)}>
            <DialogHeader>
              <DialogTitle>{t('register_extras.changes_title')}</DialogTitle>
            </DialogHeader>
            <div className="space-y-2 p-6 pt-0 text-sm text-gray-700">
              {notice.addedTo && <p>{t('register_extras.added_to_table', { table: notice.addedTo })}</p>}
              {notice.removed.length > 0 && (
                <p>{t('register_extras.no_longer_sold', { items: notice.removed.join(', ') })}</p>
              )}
              {notice.repriced.map((line, index) => (
                <p key={index}>
                  {t('register_extras.price_changed', {
                    item: line.name,
                    from: formatCurrency(line.from),
                    to: formatCurrency(line.to),
                  })}
                </p>
              ))}
              <Button className="h-11 w-full" onClick={() => setNotice(null)}>{t('register_extras.ok')}</Button>
            </div>
          </DialogContent>
        </Dialog>
      )}
    </>
  );
}
