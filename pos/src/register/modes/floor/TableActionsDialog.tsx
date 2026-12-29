import { ArrowLeftRight, Calendar, Link2, Printer, Unlink, UserCheck } from 'lucide-react';
import { Button, Dialog, DialogContent, DialogHeader, DialogTitle } from '@ury/ui';
import { t } from '../../../i18n';
import type { Table } from '../../../lib/table-api';
import { getMergeGroupMembers, isMergedTable } from '../../../lib/table-utils';
import type { TableActions } from '../../engine/useTableActions';

export interface TableActionsDialogProps {
  table: Table;
  tables: Table[];
  actions: TableActions;
  reservationsEnabled: boolean;
  onClose: () => void;
}

/** Everything that acts on a table; unavailable ones stay listed with the reason. */
export function TableActionsDialog({ table, tables, actions, reservationsEnabled, onClose }: TableActionsDialogProps) {
  const occupied = table.occupied === 1;
  const grouped = getMergeGroupMembers(table, tables).length > 1;
  const noOrder = occupied ? null : t('tables.no_active_order');

  const entries = [
    {
      label: t('order.print'),
      icon: Printer,
      reason: noOrder ?? (actions.printingTable === table.name ? t('pos_ui.printing') : null),
      run: () => actions.print(table),
    },
    { label: t('tables.merge_tables'), icon: Link2, reason: null, run: () => actions.openMerge(table) },
    {
      label: t('tables.unmerge_tables'),
      icon: Unlink,
      reason: !isMergedTable(table) ? t('tables.not_merged') : occupied ? t('floor.unmerge_busy') : null,
      run: () => actions.openUnmerge(table),
    },
    {
      label: t('tables.transfer_table'),
      icon: ArrowLeftRight,
      reason: noOrder
        ?? (grouped ? t('tables.transfer_not_for_merged') : actions.canTransfer(table) ? null : t('floor.transfer_role')),
      run: () => actions.openTransfer(table),
    },
    {
      label: t('tables.transfer_captain'),
      icon: UserCheck,
      reason: noOrder ?? (actions.showCaptainTransfer ? null : t('floor.captain_role')),
      run: () => actions.openCaptainTransfer(table),
    },
    {
      label: t('tables.reserve_table'),
      icon: Calendar,
      reason: !reservationsEnabled ? t('floor.reservations_off') : occupied ? t('tables.table_occupied') : null,
      run: () => actions.openReservation(table),
    },
  ];

  return (
    <Dialog open onOpenChange={onClose}>
      <DialogContent onClose={onClose}>
        <DialogHeader>
          <DialogTitle>{`${t('tables.table_actions')}: ${table.name}`}</DialogTitle>
        </DialogHeader>
        <div className="flex max-h-[70vh] flex-col gap-2 overflow-y-auto p-6 pt-0">
          {entries.map(({ label, icon: Icon, reason, run }) => (
            <Button
              key={label}
              variant="outline"
              className="h-auto min-h-11 justify-start gap-3 whitespace-normal py-2 text-start"
              disabled={Boolean(reason)}
              onClick={() => {
                onClose();
                // Called in the click itself so a print window is not blocked.
                void run();
              }}
            >
              <Icon className="h-4 w-4" />
              <span className="flex flex-col items-start">
                <span>{label}</span>
                {reason && <span className="text-xs font-normal">{reason}</span>}
              </span>
            </Button>
          ))}
        </div>
      </DialogContent>
    </Dialog>
  );
}
