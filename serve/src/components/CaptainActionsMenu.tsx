import { useEffect, useRef, useState, type MouseEvent as ReactMouseEvent } from 'react';
import {
  ArrowRightLeft,
  Ban,
  Loader2,
  MoreVertical,
  Printer,
  Receipt,
  Split,
  UserRound,
} from 'lucide-react';
import { Button, cn } from '@ury/ui';

/**
 * Captain order screen's secondary-actions overflow menu (PLAN.md §5/§6/§10:
 * "⋯ View order / Reprint KOT / Transfer table / Transfer Captain / Print
 * bill"). "View order" is already the default screen, so this only surfaces
 * the remaining four, plus Cancel / Split when updating an order.
 *
 * Follows the same overflow-menu convention already established in this app
 * (`TableActionsMenu.tsx` / `OrderActionsMenu.tsx`) — a `Button` + `MoreVertical`
 * trigger with an absolutely-positioned panel and click-outside-to-close —
 * rather than introducing a new `@ury/ui` primitive, since `@ury/ui` doesn't
 * yet ship a `DropdownMenu`/`Sheet` component.
 *
 * Most items are gated by their own `show*` flag from real `permissions.*`
 * fields — an item that isn't permitted is not rendered at all. Split may
 * render disabled when eligibility fails; Cancel stays behind `cancelAllowed`.
 */
interface CaptainActionsMenuProps {
  isOpen: boolean;
  onOpenChange: (open: boolean) => void;
  showReprintKot?: boolean;
  onReprintKot?: () => void;
  isReprintingKot?: boolean;
  showTransferTable?: boolean;
  onTransferTable?: () => void;
  showTransferCaptain?: boolean;
  onTransferCaptain?: () => void;
  showPrintBill?: boolean;
  onPrintBill?: () => void;
  isPrintingBill?: boolean;
  showCancel?: boolean;
  onCancel?: () => void;
  cancelDisabled?: boolean;
  showSplit?: boolean;
  onSplit?: () => void;
  splitDisabled?: boolean;
}

const CaptainActionsMenu = ({
  isOpen,
  onOpenChange,
  showReprintKot = false,
  onReprintKot,
  isReprintingKot = false,
  showTransferTable = false,
  onTransferTable,
  showTransferCaptain = false,
  onTransferCaptain,
  showPrintBill = false,
  onPrintBill,
  isPrintingBill = false,
  showCancel = false,
  onCancel,
  cancelDisabled = false,
  showSplit = false,
  onSplit,
  splitDisabled = false,
}: CaptainActionsMenuProps) => {
  const menuRef = useRef<HTMLDivElement>(null);
  const [alignEnd, setAlignEnd] = useState(true);

  useEffect(() => {
    if (!isOpen) return;

    // Align the popup to the side with more viewport space so it never clips
    // the viewport edge on small devices.
    const rect = menuRef.current?.getBoundingClientRect();
    if (rect) {
      const centerX = rect.left + rect.width / 2;
      setAlignEnd(centerX > window.innerWidth / 2);
    }

    const handleClickOutside = (event: globalThis.MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(event.target as Node)) {
        onOpenChange(false);
      }
    };

    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, [isOpen, onOpenChange]);

  if (
    !showReprintKot &&
    !showTransferTable &&
    !showTransferCaptain &&
    !showPrintBill &&
    !showCancel &&
    !showSplit
  ) {
    return null;
  }

  const handleToggle = (event: ReactMouseEvent<HTMLButtonElement>) => {
    event.stopPropagation();
    onOpenChange(!isOpen);
  };

  const handleReprintKot = (event: ReactMouseEvent<HTMLButtonElement>) => {
    event.stopPropagation();
    onOpenChange(false);
    onReprintKot?.();
  };

  const handleTransferTable = (event: ReactMouseEvent<HTMLButtonElement>) => {
    event.stopPropagation();
    onOpenChange(false);
    onTransferTable?.();
  };

  const handleTransferCaptain = (event: ReactMouseEvent<HTMLButtonElement>) => {
    event.stopPropagation();
    onOpenChange(false);
    onTransferCaptain?.();
  };

  const handlePrintBill = (event: ReactMouseEvent<HTMLButtonElement>) => {
    event.stopPropagation();
    onOpenChange(false);
    onPrintBill?.();
  };

  const handleCancel = (event: ReactMouseEvent<HTMLButtonElement>) => {
    event.stopPropagation();
    onOpenChange(false);
    onCancel?.();
  };

  const handleSplit = (event: ReactMouseEvent<HTMLButtonElement>) => {
    event.stopPropagation();
    onOpenChange(false);
    onSplit?.();
  };

  return (
    <div className="relative shrink-0" ref={menuRef}>
      <Button
        variant="ghost"
        size="icon"
        className="h-9 w-9 shrink-0 text-gray-600 hover:text-gray-900"
        onClick={handleToggle}
        aria-label="More actions"
        aria-expanded={isOpen}
      >
        <MoreVertical className="h-5 w-5" />
      </Button>

      {isOpen && (
        <div
          className={cn(
            'absolute top-full z-50 mt-1 min-w-[12rem] max-w-[calc(100vw-1rem)] rounded-lg border border-border bg-white py-1 shadow-lg',
            alignEnd ? 'right-0' : 'left-0'
          )}
        >
          {showReprintKot && (
            <Button
              variant="ghost"
              className="flex h-auto w-full justify-start gap-2 rounded-none px-4 py-2.5 text-sm font-normal text-gray-700 hover:bg-gray-100"
              onClick={handleReprintKot}
              disabled={isReprintingKot}
            >
              {isReprintingKot ? (
                <Loader2 className="h-4 w-4 shrink-0 animate-spin" />
              ) : (
                <Printer className="h-4 w-4 shrink-0" />
              )}
              Reprint KOT
            </Button>
          )}
          {showTransferTable && (
            <Button
              variant="ghost"
              className="flex h-auto w-full justify-start gap-2 rounded-none px-4 py-2.5 text-sm font-normal text-gray-700 hover:bg-gray-100"
              onClick={handleTransferTable}
            >
              <ArrowRightLeft className="h-4 w-4 shrink-0" />
              Transfer table
            </Button>
          )}
          {showTransferCaptain && (
            <Button
              variant="ghost"
              className="flex h-auto w-full justify-start gap-2 rounded-none px-4 py-2.5 text-sm font-normal text-gray-700 hover:bg-gray-100"
              onClick={handleTransferCaptain}
            >
              <UserRound className="h-4 w-4 shrink-0" />
              Transfer captain
            </Button>
          )}
          {showPrintBill && (
            <Button
              variant="ghost"
              className="flex h-auto w-full justify-start gap-2 rounded-none px-4 py-2.5 text-sm font-normal text-gray-700 hover:bg-gray-100"
              onClick={handlePrintBill}
              disabled={isPrintingBill}
            >
              {isPrintingBill ? (
                <Loader2 className="h-4 w-4 shrink-0 animate-spin" />
              ) : (
                <Receipt className="h-4 w-4 shrink-0" />
              )}
              Print bill
            </Button>
          )}
          {showSplit && (
            <Button
              variant="ghost"
              className="flex h-auto w-full justify-start gap-2 rounded-none px-4 py-2.5 text-sm font-normal text-gray-700 hover:bg-gray-100"
              onClick={handleSplit}
              disabled={splitDisabled}
            >
              <Split className="h-4 w-4 shrink-0" />
              Split
            </Button>
          )}
          {showCancel && (
            <Button
              variant="ghost"
              className="flex h-auto w-full justify-start gap-2 rounded-none px-4 py-2.5 text-sm font-normal text-red-700 hover:bg-red-50"
              onClick={handleCancel}
              disabled={cancelDisabled}
            >
              <Ban className="h-4 w-4 shrink-0" />
              Cancel
            </Button>
          )}
        </div>
      )}
    </div>
  );
};

export default CaptainActionsMenu;
