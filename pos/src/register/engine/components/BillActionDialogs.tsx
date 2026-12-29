import { useMemo } from 'react';
import { Button, Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, Textarea } from '@ury/ui';
import BillMergeDialog from '../../../components/BillMergeDialog';
import BillSplitDialog from '../../../components/BillSplitDialog';
import CaptainTransferDialog from '../../../components/CaptainTransferDialog';
import TableMergeDialog from '../../../components/TableMergeDialog';
import TableReservationDialog from '../../../components/TableReservationDialog';
import TableTransferDialog from '../../../components/TableTransferDialog';
import TableUnmergeDialog from '../../../components/TableUnmergeDialog';
import { t } from '../../../i18n';
import type { BillActions } from '../useBillActions';
import type { TableActions } from '../useTableActions';

/** The dialogs behind `useBillActions`. Render once per screen that uses it. */
export function BillActionDialogs({ actions }: { actions: BillActions }) {
  const { bill, items } = actions;
  const { cancel, split, merge, transfers } = actions.dialogs;
  const customer = bill?.customer;
  const phone = bill?.mobile_number;
  // Stable identity: the split dialog resets itself when this changes.
  const sourceCustomer = useMemo(
    () => (customer ? { id: customer, name: customer, phone: phone ?? '' } : null),
    [customer, phone],
  );

  if (!bill) return null;

  return (
    <>
      <Dialog open={cancel.open} onOpenChange={cancel.setOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{t('order.cancel_order')}</DialogTitle>
            <DialogDescription>
              {t('errors.enter_cancel_reason')}
            </DialogDescription>
          </DialogHeader>
          <div className="px-6 mb-3">
          <Textarea
            placeholder={t('order.enter_cancel_reason')}
            value={cancel.reason}
            onChange={e => cancel.setReason(e.target.value)}
            disabled={cancel.isSubmitting}
            autoFocus
          />
          </div>
          <DialogFooter>
            <Button variant="outline" className="h-11" onClick={() => cancel.setOpen(false)} disabled={cancel.isSubmitting}>
              {t('order.keep_order')}
            </Button>
            <Button variant="danger" className="h-11" onClick={cancel.confirm} disabled={cancel.isSubmitting}>
              {cancel.isSubmitting ? t('common.cancelling') : t('order.cancel_order')}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
      <BillMergeDialog
        open={merge.open}
        onOpenChange={merge.setOpen}
        invoiceName={bill.name}
        onConfirm={merge.confirm}
      />
      <BillSplitDialog
        open={split.open}
        onOpenChange={split.setOpen}
        invoiceName={bill.name}
        items={items}
        sourceCustomer={sourceCustomer}
        onConfirm={split.confirm}
      />
      {transfers.source && (
        <TableTransferDialog
          open
          onOpenChange={(open) => {
            if (!open) transfers.close();
          }}
          sourceTable={transfers.source}
          destinationTables={transfers.destinations}
          loading={transfers.loading}
          onConfirm={transfers.confirm}
        />
      )}
      {transfers.captain && (
        <CaptainTransferDialog
          open
          onOpenChange={(open) => {
            if (!open) transfers.closeCaptain();
          }}
          currentCaptain={transfers.captain.currentCaptain}
          onConfirm={transfers.confirmCaptain}
        />
      )}
    </>
  );
}

/** The dialogs behind `useTableActions`. */
export function TableActionDialogs({ actions }: { actions: TableActions }) {
  const { merge, unmerge, transfers, reservation } = actions;

  return (
    <>
      <TableMergeDialog
        open={merge.source !== null}
        onOpenChange={(open) => {
          if (!open) merge.close();
        }}
        sourceTable={merge.source}
        availableTables={merge.availableTables}
        onConfirm={merge.confirm}
      />

      <TableUnmergeDialog
        open={unmerge.source !== null}
        onOpenChange={(open) => {
          if (!open) unmerge.close();
        }}
        sourceTable={unmerge.source}
        groupMembers={unmerge.groupMembers}
        onConfirm={unmerge.confirm}
      />

      <TableTransferDialog
        open={transfers.source !== null}
        onOpenChange={(open) => {
          if (!open) transfers.close();
        }}
        sourceTable={transfers.source}
        destinationTables={transfers.destinations}
        loading={transfers.loading}
        onConfirm={transfers.confirm}
      />

      <CaptainTransferDialog
        open={transfers.captain !== null}
        onOpenChange={(open) => {
          if (!open) transfers.closeCaptain();
        }}
        currentCaptain={transfers.captain?.currentCaptain ?? ''}
        onConfirm={transfers.confirmCaptain}
      />

      <TableReservationDialog
        open={reservation.table !== null}
        table={reservation.table}
        onOpenChange={(open) => {
          if (!open) reservation.close();
        }}
        onConfirm={reservation.confirm}
      />
    </>
  );
}
