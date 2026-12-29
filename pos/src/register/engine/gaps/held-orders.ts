import { create } from 'zustand';
import { v4 as uuidv4 } from 'uuid';
import type { OrderType } from '../../../data/order-types';
import {
  isCartDirty,
  isCartLocked,
  loadOrderMenu,
  repriceLines,
  restoreNewOrder,
  usePOSStore,
  type NewOrderDraft,
} from '../../../store/pos-store';
import { useRootStore } from '../../../store/root-store';
import { newBill } from '../useBill';
import { deviceKey, readJson, writeJson } from './device-key';

export const MAX_HELD = 20;

export interface HeldOrder extends NewOrderDraft {
  id: string;
  at: number;
}

export interface RetrieveResult {
  /** 'unavailable': none of its items is on the menu, so it stays held. */
  status: 'ok' | 'dirty' | 'failed' | 'unavailable';
  /** Names of lines that are no longer sold. */
  removed: string[];
  repriced: Array<{ name: string; from: number; to: number }>;
  /** Table that already had an order: the held lines were added to it. */
  addedTo?: string;
}

// The list lives in storage; this only tells the screen to read it again.
const useVersion = create<{ version: number }>(() => ({ version: 0 }));

const write = (key: string, orders: HeldOrder[]): boolean => {
  const ok = writeJson(key, orders);
  if (ok) useVersion.setState(state => ({ version: state.version + 1 }));
  return ok;
};

const result = (status: RetrieveResult['status'], extra: Partial<RetrieveResult> = {}): RetrieveResult =>
  ({ status, removed: [], repriced: [], ...extra });

/** Unsent new orders parked on this device, per POS Profile and user. */
export function useHeldOrders() {
  useVersion(state => state.version);
  const state = usePOSStore();
  const user = useRootStore(root => root.user);
  const key = state.posProfile?.name && user?.name
    ? deviceKey('ury_pos_held', state.posProfile.name, user.name)
    : null;
  const read = () => (key ? readJson<HeldOrder[]>(key, []) : []);

  const canHold = Boolean(
    key && !state.isUpdatingOrder && !state.savedInvoice && !state.isSending && !state.orderLoading
    && state.activeOrders.length > 0
  );

  const hold = (): 'held' | 'full' | 'refused' | 'failed' => {
    const now = usePOSStore.getState();
    if (!key || now.isUpdatingOrder || now.savedInvoice || now.isSending || now.activeOrders.length === 0) {
      return 'refused';
    }
    const orders = read();
    if (orders.length >= MAX_HELD) return 'full';
    const held: HeldOrder = {
      id: uuidv4(),
      at: Date.now(),
      orderType: now.selectedOrderType as OrderType,
      table: now.selectedTable,
      room: now.selectedRoom,
      customer: now.selectedCustomer,
      customerSource: now.customerSource,
      aggregator: now.selectedAggregator,
      pax: now.noOfPax,
      comment: now.orderComment,
      lines: now.activeOrders,
    };
    // Cleared only once the order is safely stored.
    if (!write(key, [...orders, held])) return 'failed';
    newBill({ discard: true });
    return 'held';
  };

  const remove = (id: string) => {
    if (key) write(key, read().filter(order => order.id !== id));
  };

  /** Loads a held order at today's menu prices. Refuses unsent changes unless `discard`. */
  const retrieve = async (id: string, { discard = false } = {}): Promise<RetrieveResult> => {
    const held = read().find(order => order.id === id);
    const before = usePOSStore.getState();
    const profile = before.posProfile;
    if (!held || !profile || before.isSending) return result('failed');
    if (!discard && isCartDirty(before)) return result('dirty');

    let menu;
    try {
      menu = await loadOrderMenu(profile.name, held.room, held.orderType, held.aggregator?.customer);
    } catch (error) {
      console.error('Failed to load the menu for a held order:', error);
      return result('failed');
    }
    // Lines added while the menu was loading must not be overwritten.
    if (usePOSStore.getState().activeOrders !== before.activeOrders) return result('dirty');

    const { kept, removed: gone } = repriceLines(held.lines, menu);
    const removed = gone.map(line => line.name);
    if (kept.length === 0) return result('unavailable', { removed });
    const { getItemPrice } = usePOSStore.getState();
    const repriced = kept.flatMap(line => {
      const old = held.lines.find(entry => entry.uniqueId === line.uniqueId)!;
      const from = getItemPrice(old);
      const to = getItemPrice(line);
      return from === to ? [] : [{ name: line.name, from, to }];
    });

    restoreNewOrder({ ...held, lines: kept }, menu);
    let addedTo: string | undefined;
    if (held.orderType === 'Dine In' && held.table) {
      // The table may have been taken meanwhile: its order is loaded and these lines added.
      usePOSStore.setState({ carryCartToTable: true });
      await usePOSStore.getState().loadTableOrder(held.table);
      const now = usePOSStore.getState();
      // The load was overtaken or failed: the lines are not on an order, so they stay held.
      if (now.selectedTable !== held.table || now.activeOrders.length === 0) return result('failed');
      if (isCartLocked(now)) {
        newBill({ discard: true });
        return result('failed');
      }
      if (now.isUpdatingOrder) addedTo = held.table;
      else {
        usePOSStore.setState({
          selectedCustomer: held.customer,
          customerSource: held.customerSource,
          noOfPax: held.pax,
          orderComment: held.comment,
        });
      }
    }
    remove(id);
    return result('ok', { removed, repriced, addedTo });
  };

  return { orders: read(), canHold, hold, retrieve, remove };
}
