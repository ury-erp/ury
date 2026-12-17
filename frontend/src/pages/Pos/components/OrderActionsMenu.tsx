import { useEffect, useRef, type MouseEvent as ReactMouseEvent } from 'react';
import { GitMerge, MoreVertical, Printer, SplitSquareHorizontal } from 'lucide-react';
import { Button } from '@ury/ui';
import { t } from '../i18n';

interface OrderActionsMenuProps {
  isOpen: boolean;
  onOpenChange: (open: boolean) => void;
  showSplitBill?: boolean;
  onSplitBill?: () => void;
  showMergeBill?: boolean;
  onMergeBill?: () => void;
  showReprintKOT?: boolean;
  onReprintKOT?: () => void;
}

const OrderActionsMenu = ({
  isOpen,
  onOpenChange,
  showSplitBill = false,
  onSplitBill,
  showMergeBill = false,
  onMergeBill,
  showReprintKOT = false,
  onReprintKOT,
}: OrderActionsMenuProps) => {
  const menuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!isOpen) return;

    const handleClickOutside = (event: globalThis.MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(event.target as Node)) {
        onOpenChange(false);
      }
    };

    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, [isOpen, onOpenChange]);

  if (!showSplitBill && !showMergeBill && !showReprintKOT) {
    return null;
  }

  const handleToggle = (event: ReactMouseEvent<HTMLButtonElement>) => {
    event.stopPropagation();
    onOpenChange(!isOpen);
  };

  const handleSplitBill = (event: ReactMouseEvent<HTMLButtonElement>) => {
    event.stopPropagation();
    onOpenChange(false);
    onSplitBill?.();
  };

  const handleMergeBill = (event: ReactMouseEvent<HTMLButtonElement>) => {
    event.stopPropagation();
    onOpenChange(false);
    onMergeBill?.();
  };

  const handleReprintKOT = (event: ReactMouseEvent<HTMLButtonElement>) => {
    event.stopPropagation();
    onOpenChange(false);
    onReprintKOT?.();
  };

  return (
    <div className="relative shrink-0" ref={menuRef}>
      <Button
        variant="ghost"
        size="icon"
        className="h-8 w-8 shrink-0 text-muted-foreground hover:text-foreground"
        onClick={handleToggle}
        aria-label={t('order.order_actions')}
        aria-expanded={isOpen}
      >
        <MoreVertical className="h-4 w-4" />
      </Button>

      {isOpen && (
        <div className="absolute right-0 top-full z-50 mt-1 w-48 rounded-[9px] border border-hair2 bg-card shadow-md overflow-hidden">
          {showMergeBill && (
            <Button
              variant="ghost"
              className="flex h-auto w-full justify-start gap-2 rounded-none px-3.5 py-2 text-[12.5px] font-normal text-muted-foreground hover:bg-muted"
              onClick={handleMergeBill}
            >
              <GitMerge className="h-4 w-4 shrink-0" />
              {t('bill_merge.merge_bill')}
            </Button>
          )}
          {showSplitBill && (
            <Button
              variant="ghost"
              className="flex h-auto w-full justify-start gap-2 rounded-none px-3.5 py-2 text-[12.5px] font-normal text-muted-foreground hover:bg-muted"
              onClick={handleSplitBill}
            >
              <SplitSquareHorizontal className="h-4 w-4 shrink-0" />
              {t('bill_split.split_bill')}
            </Button>
          )}
          {showReprintKOT && (
            <Button
              variant="ghost"
              className="flex h-auto w-full justify-start gap-2 rounded-none px-3.5 py-2 text-[12.5px] font-normal text-muted-foreground hover:bg-muted"
              onClick={handleReprintKOT}
            >
              <Printer className="h-4 w-4 shrink-0" />
              {t('cart.reprint_kot')}
            </Button>
          )}
        </div>
      )}
    </div>
  );
};

export default OrderActionsMenu;
