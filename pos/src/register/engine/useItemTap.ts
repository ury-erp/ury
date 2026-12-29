import { useCallback, useEffect, useRef, useState } from 'react';
import type { KeyboardEvent, MouseEvent, PointerEvent } from 'react';
import { showToast } from '@ury/ui';
import { isCartLocked, usePOSStore, type MenuItem } from '../../store/pos-store';
import { t } from '../../i18n';
import type { UseMenu } from './useMenu';

export const LONG_PRESS_MS = 450;
const MOVE_TOLERANCE_PX = 10;

export type ItemTapMenu = Pick<UseMenu, 'isUnavailable' | 'unavailableReason' | 'headroom'>;

/**
 * Item button behaviour: a tap adds one at once; press and hold, right click or
 * Shift+Enter opens the options dialog (render ProductDialog while `isDialogOpen`).
 */
export function useItemTap(menu: ItemTapMenu) {
  const [isDialogOpen, setDialogOpen] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const pressStart = useRef<{ x: number; y: number } | null>(null);
  // Set once a press opened the dialog, so the click that follows does not also add.
  const opened = useRef(false);

  const cancelPress = useCallback(() => {
    clearTimeout(timer.current);
    pressStart.current = null;
  }, []);

  useEffect(() => cancelPress, [cancelPress]);

  const canAdd = (item: MenuItem): boolean => {
    const state = usePOSStore.getState();
    if (state.isMenuInteractionDisabled() || state.isOrderInteractionDisabled()) {
      showToast.error(t(state.orderLoading ? 'errors.order_loading' : 'errors.menu_loading'));
      return false;
    }
    if (state.isPaying) {
      showToast.error(t('errors.payment_in_progress'));
      return false;
    }
    if (state.isSending) {
      showToast.error(t('errors.send_in_progress'));
      return false;
    }
    if (isCartLocked(state)) {
      showToast.error(t('errors.merged_bill_locked'));
      return false;
    }
    if (menu.isUnavailable(item)) {
      showToast.error(menu.unavailableReason(item) || t('menu.unavailable'));
      return false;
    }
    return true;
  };

  /** Adds one to the item's line without a note. */
  const add = (item: MenuItem): boolean => {
    if (!canAdd(item)) return false;
    const headroom = menu.headroom(item);
    if (headroom !== undefined && headroom < 1) {
      showToast.error(t('cart.insufficient_capacity'));
      return false;
    }
    const state = usePOSStore.getState();
    const line = state.activeOrders.find(
      (entry) => entry.id === item.id && !entry.comment && !entry.selectedVariant && !entry.selectedAddons?.length
    );
    if (line && !state.validateQuantity(line.quantity + 1)) {
      showToast.error(t('errors.max_quantity_reached'));
      return false;
    }
    state.addToOrder({ ...item, quantity: 1 });
    return true;
  };

  const openOptions = (item: MenuItem): boolean => {
    if (!canAdd(item)) return false;
    usePOSStore.getState().setSelectedItem(item);
    setDialogOpen(true);
    return true;
  };

  const closeDialog = useCallback(() => {
    setDialogOpen(false);
    usePOSStore.getState().setSelectedItem(null);
  }, []);

  const bind = (item: MenuItem) => ({
    onPointerDown: (event: PointerEvent) => {
      cancelPress();
      opened.current = false;
      if (event.button !== 0) return;
      pressStart.current = { x: event.clientX, y: event.clientY };
      timer.current = setTimeout(() => {
        opened.current = true;
        openOptions(item);
      }, LONG_PRESS_MS);
    },
    onPointerMove: (event: PointerEvent) => {
      const start = pressStart.current;
      if (start && Math.hypot(event.clientX - start.x, event.clientY - start.y) > MOVE_TOLERANCE_PX) {
        cancelPress();
      }
    },
    onPointerUp: cancelPress,
    onPointerLeave: cancelPress,
    onPointerCancel: cancelPress,
    onClick: () => {
      cancelPress();
      if (opened.current) {
        opened.current = false;
        return;
      }
      add(item);
    },
    onContextMenu: (event: MouseEvent) => {
      event.preventDefault();
      cancelPress();
      // A touch long press also raises contextmenu; open only once.
      if (opened.current) return;
      opened.current = true;
      openOptions(item);
    },
    onKeyDown: (event: KeyboardEvent) => {
      opened.current = false;
      if (event.key === 'Enter' && event.shiftKey) {
        event.preventDefault();
        openOptions(item);
      }
    },
  });

  return { bind, add, openOptions, isDialogOpen, closeDialog };
}
