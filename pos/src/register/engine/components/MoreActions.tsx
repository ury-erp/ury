import { useState } from 'react';
import { ArrowLeftRight, GitMerge, MoreHorizontal, Printer, ReceiptText, SplitSquareHorizontal, UserCheck, X } from 'lucide-react';
import { Button, Dialog, DialogContent, DialogHeader, DialogTitle, cn } from '@ury/ui';
import { t } from '../../../i18n';
import type { BillActions } from '../useBillActions';

const ACTIONS = [
  { key: 'print', label: 'order.print', icon: Printer },
  { key: 'reprintKot', label: 'cart.reprint_kot', icon: ReceiptText },
  { key: 'split', label: 'bill_split.split_bill', icon: SplitSquareHorizontal },
  { key: 'merge', label: 'bill_merge.merge_bill', icon: GitMerge },
  { key: 'transferTable', label: 'tables.transfer_table', icon: ArrowLeftRight },
  { key: 'transferCaptain', label: 'tables.transfer_captain', icon: UserCheck },
  { key: 'cancel', label: 'order.cancel_order', icon: X },
] as const;

/** Every bill action; unavailable ones stay listed with the reason. Pair with BillActionDialogs. */
export function MoreActions({ actions, className }: { actions: BillActions; className?: string }) {
  const [open, setOpen] = useState(false);

  return (
    <>
      <Button variant="outline" className={cn('h-11 gap-2', className)} onClick={() => setOpen(true)}>
        <MoreHorizontal className="h-4 w-4" />
        {t('bill_actions.more')}
      </Button>
      {open && (
        <Dialog open onOpenChange={setOpen}>
          <DialogContent onClose={() => setOpen(false)}>
            <DialogHeader>
              <DialogTitle>{t('order.order_actions')}</DialogTitle>
            </DialogHeader>
            <div className="flex flex-col gap-2 p-6 pt-0">
              {ACTIONS.map(({ key, label, icon: Icon }) => {
                const action = actions[key];
                return (
                  <Button
                    key={key}
                    variant="outline"
                    className="h-auto min-h-11 justify-start gap-3 whitespace-normal py-2 text-start"
                    disabled={!action.allowed || (key === 'print' && actions.isPrinting)}
                    onClick={() => {
                      setOpen(false);
                      // Called in the click itself so a print window is not blocked.
                      void action.run();
                    }}
                  >
                    <Icon className="h-4 w-4" />
                    <span className="flex flex-col items-start">
                      <span>{t(label)}</span>
                      {action.reason && <span className="text-xs font-normal">{action.reason}</span>}
                    </span>
                  </Button>
                );
              })}
            </div>
          </DialogContent>
        </Dialog>
      )}
    </>
  );
}
