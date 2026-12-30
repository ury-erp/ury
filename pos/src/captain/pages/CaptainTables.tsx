import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { AlertTriangle, Square } from 'lucide-react';
import { Button, Spinner, showToast } from '@ury/ui';
import { useCaptainContext } from '../hooks/useCaptainContext';
import { getRooms, getTables, checkTableReservation, type Room, type Table } from '../../lib/table-api';
import { getTableOrder } from '../../lib/order-api';
import { getMergeGroupMembers, sortTablesByMergeGroups, formatReservationTime, isReservationLockWindowActive, filterOperationalTables } from '../../lib/table-utils';
import { resolveAttentionThreshold, useAttentionClock } from '../../lib/table-attention';
import { usePOSStore } from '../../store/pos-store';
import { parseFrappeError } from '../../lib/pos-opening-api';
import { applyTableOccupancyUpdate, subscribeTableOccupancy, type TableOccupancyUpdate } from '@ury/core';
import { t } from '../../i18n';
import {
  getActiveTableOrders,
  getUserFullNames,
  type ActiveTableOrder,
} from '../lib/captain-table-api';
import CaptainTableCard, {
  type CaptainTableOwnership,
} from '../components/CaptainTableCard';
import CounterDialog from '../components/CounterDialog';
import { lastCounter, rememberCounter } from '../lib/last-counter';

/**
 * Captain "Tables" home screen (`/order`). See PLAN.md §5/§6 for the
 * intended IA. Mobile-first: large single-tap table cards, room tabs,
 * no cashier-oriented chrome (no payment/discount/settlement affordances —
 * those never belong on this screen for a Captain, per PLAN §6).
 */
export default function CaptainTables() {
  const navigate = useNavigate();
  const {
    context,
    capabilities,
    branch,
    rooms,
    isLoading: contextLoading,
    error: contextError,
  } = useCaptainContext();

  const currentUser = context?.user ?? null;
  const canAccessOtherCaptainsTables = Boolean(capabilities?.canAccessOtherCaptainsTables);

  // Attention badge (legacy urypos parity). The threshold comes from the REAL
  // cached POS Profile in the POS store — `useCaptainContext`'s shimmed
  // `posProfile.tableAttention` is a hard-coded 0 placeholder, not the
  // configured value. Positive minutes only; zero/missing disables the badge.
  // The clock re-ticks at least every 30 s and immediately on visibility
  // resume so badges light up and clear on their own; the offset fetch and
  // the timer live here, once for the whole grid — cards stay timer-free.
  const posProfile = usePOSStore((state) => state.posProfile);
  const attentionThresholdMinutes = resolveAttentionThreshold(posProfile?.tableAttention);
  const attentionClock = useAttentionClock();
  const selectCounter = usePOSStore((state) => state.selectCounter);
  // Table whose new order is waiting for a counter to be chosen.
  const [pickingFor, setPickingFor] = useState<string | null>(null);

  const [selectedRoom, setSelectedRoom] = useState<string | null>(null);
  const [branchRooms, setBranchRooms] = useState<Room[]>([]);
  const [roomsLoading, setRoomsLoading] = useState(false);
  const [tables, setTables] = useState<Table[]>([]);
  const [activeOrders, setActiveOrders] = useState<Map<string, ActiveTableOrder>>(new Map());
  const [ownerNames, setOwnerNames] = useState<Map<string, string>>(new Map());
  const [tablesLoading, setTablesLoading] = useState(false);
  const [tablesError, setTablesError] = useState<string | null>(null);

  // `get_captain_context()`'s `rooms` field (from `getRoom()` in
  // `ury/ury_pos/api.py`) reflects the Captain's own room *assignment*, not
  // "which rooms exist" — a Captain assigned at the branch level (not a
  // specific room) gets back a row with `name: null`, which is not a usable
  // room selector value. The Cashier `Table.tsx` doesn't use `getRoom()` for
  // its room selector at all; it lists ALL branch rooms via `getRooms(branch)`
  // and lets the user pick. Match that pattern here — every table needs to be
  // reachable regardless of whether this Captain has a narrow room
  // assignment. Disabled rooms are excluded by getRooms; existing orders
  // remain available through their direct/order-history workflows.
  useEffect(() => {
    if (!branch) return;
    let cancelled = false;
    setRoomsLoading(true);
    getRooms(branch)
      .then((fetched) => {
        if (cancelled) return;
        setBranchRooms(fetched);
      })
      .catch(() => {
        if (!cancelled) setBranchRooms([]);
      })
      .finally(() => {
        if (!cancelled) setRoomsLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [branch]);

  // Default the selected tab to the Captain's own assigned room if they have
  // one (a real, non-null room name from get_captain_context), else the
  // first enabled branch room.
  useEffect(() => {
    if (branchRooms.length === 0) {
      if (selectedRoom) setSelectedRoom(null);
      return;
    }
    if (selectedRoom && branchRooms.some((room) => room.name === selectedRoom)) return;
    const assignedRoomName = rooms.find((r) => r.name)?.name;
    const defaultRoom = branchRooms.find((r) => r.name === assignedRoomName) ?? branchRooms[0];
    setSelectedRoom(defaultRoom.name);
  }, [branchRooms, rooms, selectedRoom]);

  const loadTables = useCallback(async (roomName: string) => {
    setTablesLoading(true);
    setTablesError(null);
    try {
      const fetchedTables = await getTables(roomName);
      // Hide disabled free tables; keep disabled occupied tables reachable so
      // their open orders can be settled. Refresh brings back re-enabled ones.
      setTables(sortTablesByMergeGroups(filterOperationalTables(fetchedTables)));
    } catch (err) {
      console.error(err);
      setTablesError('Failed to load tables');
      setTables([]);
    } finally {
      setTablesLoading(false);
    }
  }, []);

  const loadActiveOrders = useCallback(async (branchName: string) => {
    try {
      const orders = await getActiveTableOrders(branchName);
      setActiveOrders(orders);

      const waiters = Array.from(orders.values()).map((order) => order.waiter);
      const names = await getUserFullNames(waiters);
      setOwnerNames(names);
    } catch (err) {
      // Non-fatal: table grid still renders with occupied/free state from
      // the bulk table list, just without waiter/total annotations.
      console.error('Failed to load active table orders', err);
    }
  }, []);

  useEffect(() => {
    if (selectedRoom) {
      loadTables(selectedRoom);
    }
    if (branch) {
      loadActiveOrders(branch);
    }
  }, [selectedRoom, branch, loadTables, loadActiveOrders]);

  const refresh = useCallback(() => {
    if (selectedRoom) loadTables(selectedRoom);
    if (branch) loadActiveOrders(branch);
  }, [selectedRoom, branch, loadTables, loadActiveOrders]);

  const tablesRef = useRef<Table[]>([]);
  const loadTablesRef = useRef(loadTables);
  const loadActiveOrdersRef = useRef(loadActiveOrders);
  const refreshRef = useRef(refresh);

  useEffect(() => {
    tablesRef.current = tables;
    loadTablesRef.current = loadTables;
    loadActiveOrdersRef.current = loadActiveOrders;
    refreshRef.current = refresh;
  }, [tables, loadTables, loadActiveOrders, refresh]);

  useEffect(() => {
    if (!selectedRoom) return;

    const handleOccupancyUpdate = (payload: TableOccupancyUpdate) => {
      if (payload.restaurant_room !== selectedRoom) return;
      const result = applyTableOccupancyUpdate(tablesRef.current, payload);
      if (!result.found) {
        void loadTablesRef.current(selectedRoom);
        if (branch) void loadActiveOrdersRef.current(branch);
        return;
      }
      if (!result.changed) return;

      const nextTables = sortTablesByMergeGroups(filterOperationalTables(result.tables));
      tablesRef.current = nextTables;
      setTables(nextTables);
      if (branch) void loadActiveOrdersRef.current(branch);
    };

    const reconcile = () => refreshRef.current();
    const handleVisibilityChange = () => {
      if (document.visibilityState === 'visible') reconcile();
    };
    const unsubscribe = subscribeTableOccupancy(handleOccupancyUpdate, reconcile);
    window.addEventListener('online', reconcile);
    document.addEventListener('visibilitychange', handleVisibilityChange);

    return () => {
      unsubscribe();
      window.removeEventListener('online', reconcile);
      document.removeEventListener('visibilitychange', handleVisibilityChange);
    };
  }, [selectedRoom, branch]);

  const tableGroups = useMemo(() => sortTablesByMergeGroups(tables), [tables]);

  const resolveOwnership = useCallback(
    (table: Table, order: ActiveTableOrder | undefined): CaptainTableOwnership => {
      if (table.occupied !== 1) return 'free';
      if (!order) return 'occupied-unknown';
      return order.waiter === currentUser ? 'mine' : 'other';
    },
    [currentUser]
  );

  const openNewOrder = async (tableName: string, counter?: string) => {
    setPickingFor(null);
    try {
      if (counter) {
        await selectCounter(counter);
        rememberCounter(counter);
      }
      navigate(`/order/table/${tableName}`);
    } catch (err) {
      showToast.error(parseFrappeError(err) || t('captain.api_error'));
    }
  };

  const startNewOrder = (tableName: string) => {
    const counters = context?.counters ?? [];
    if (counters.length > 1) setPickingFor(tableName);
    else openNewOrder(tableName, counters[0]);
  };

  const handleTableTap = async (table: Table, order: ActiveTableOrder | undefined) => {
    const ownership = resolveOwnership(table, order);

    if (ownership === 'free') {
      try {
        const orderRes = await getTableOrder(table.name);
        const existingInvoice = orderRes?.message;
        if (
          existingInvoice &&
          existingInvoice.name &&
          existingInvoice.docstatus === 0 &&
          existingInvoice.invoice_printed !== 1
        ) {
          navigate(`/order/table/${table.name}`);
          return;
        }
      } catch {}

      try {
        const res = await checkTableReservation(table.name);
        if (
          res &&
          (res.is_lock_window_active || isReservationLockWindowActive(res)) &&
          res.status === 'Confirmed'
        ) {
          const timeStr = formatReservationTime(res.reserved_at);
          showToast.error(t('tables.reserved_choose_another', { table: table.name, time: timeStr }));
          return;
        }
      } catch (err) {
        console.error(err);
      }
      startNewOrder(table.name);
      return;
    }

    if (ownership === 'mine') {
      navigate(`/order/table/${table.name}`);
      return;
    }

    // Occupied table with NO active order in activeOrders (e.g. Completed reservation table)
    if (ownership === 'occupied-unknown') {
      try {
        const orderRes = await getTableOrder(table.name);
        const existingInvoice = orderRes?.message;
        if (
          existingInvoice &&
          existingInvoice.name &&
          existingInvoice.docstatus === 0
        ) {
          if (
            existingInvoice.waiter === currentUser ||
            canAccessOtherCaptainsTables
          ) {
            navigate(`/order/table/${table.name}`);
            return;
          }
          const waiterName = existingInvoice.waiter
            ? (ownerNames.get(existingInvoice.waiter) ?? existingInvoice.waiter)
            : null;
          showToast.error(waiterName ? t('tables.assigned_to', { owner: waiterName }) : t('tables.table_occupied'));
          return;
        }
      } catch {}

      // Table is occupied but has no active invoice/waiter yet (e.g. Completed reservation).
      // Verify no active Confirmed reservation lock window before opening table.
      try {
        const res = await checkTableReservation(table.name);
        if (
          res &&
          (res.is_lock_window_active || isReservationLockWindowActive(res)) &&
          res.status === 'Confirmed'
        ) {
          const timeStr = formatReservationTime(res.reserved_at);
          showToast.error(t('tables.reserved_choose_another', { table: table.name, time: timeStr }));
          return;
        }
      } catch (err) {
        console.error(err);
      }

      // Any permitted Order Taker can access and take the order
      startNewOrder(table.name);
      return;
    }

    // Occupied by someone else:
    // elevated/transfer access overrides the base restriction.
    if (canAccessOtherCaptainsTables) {
      navigate(`/order/table/${table.name}`);
      return;
    }

    const ownerName = order ? ownerNames.get(order.waiter) ?? order.waiter : null;
    showToast.error(ownerName ? t('tables.assigned_to', { owner: ownerName }) : t('tables.table_occupied'));
  };

  const isLoading = contextLoading || (roomsLoading && branchRooms.length === 0);
  const error = contextError;

  if (isLoading) {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <Spinner message={t('captain.loading_context')} />
      </div>
    );
  }

  if (error) {
    return (
      <div className="flex min-h-screen items-center justify-center p-6">
        <div className="text-center">
          <AlertTriangle className="mx-auto mb-3 h-8 w-8 text-red-600" />
          <h2 className="mb-1 text-lg font-semibold text-gray-800">{t('captain.unable_load_tables')}</h2>
          <p className="text-sm text-gray-600">{error}</p>
        </div>
      </div>
    );
  }

  return (
    <div className="flex min-h-screen flex-col bg-gray-50">
      <div className="sticky top-0 z-10 border-b border-border bg-white p-3">
        <div className="flex items-center justify-between gap-2">
          <h1 className="text-lg font-bold text-gray-900">{t('captain.tables')}</h1>
          <Button variant="ghost" size="sm" onClick={refresh}>
            {t('common.refresh')}
          </Button>
        </div>

        {branchRooms.length > 0 && (
          <div className="mt-2 flex gap-2 overflow-x-auto pb-1">
            {branchRooms.map((room) => (
              <Button
                key={room.name}
                variant="tab"
                size="sm"
                data-selected={selectedRoom === room.name}
                onClick={() => setSelectedRoom(room.name)}
                className="h-9 shrink-0"
              >
                {room.name}
              </Button>
            ))}
          </div>
        )}
      </div>

      <div className="flex-1 p-3">
        {branchRooms.length === 0 ? (
          <div className="flex h-full flex-col items-center justify-center gap-2 py-16 text-gray-500">
            <AlertTriangle className="h-8 w-8" />
            <p className="text-sm">{t('captain.no_rooms')}</p>
          </div>
        ) : tablesError ? (
          <div className="flex h-full flex-col items-center justify-center gap-2 py-16 text-red-500">
            <AlertTriangle className="h-8 w-8" />
            <p className="text-sm">{tablesError}</p>
          </div>
        ) : tablesLoading ? (
          <Spinner message={t('common.loading_tables')} />
        ) : tableGroups.length === 0 ? (
          <div className="flex h-full flex-col items-center justify-center gap-2 py-16 text-gray-500">
            <Square className="h-8 w-8" />
            <p className="text-sm">{t('captain.no_tables_in_room')}</p>
          </div>
        ) : (
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-4">
            {tableGroups.map((table) => {
              const order = activeOrders.get(table.name);
              const ownership = resolveOwnership(table, order);
              const ownerName = order ? ownerNames.get(order.waiter) ?? order.waiter : undefined;
              const mergePartners = getMergeGroupMembers(table, tables).filter(
                (name) => name !== table.name
              );

              return (
                <CaptainTableCard
                  key={table.name}
                  table={table}
                  order={order}
                  ownership={ownership}
                  ownerName={ownership === 'mine' ? undefined : ownerName}
                  mergePartners={mergePartners}
                  attentionThresholdMinutes={attentionThresholdMinutes}
                  serverTimeOffsetMs={attentionClock.serverTimeOffsetMs}
                  nowMs={attentionClock.nowMs}
                  onTap={() => handleTableTap(table, order)}
                />
              );
            })}
          </div>
        )}
      </div>

      <CounterDialog
        open={pickingFor !== null}
        counters={context?.counters ?? []}
        lastCounter={lastCounter()}
        onSelect={(counter) => pickingFor && openNewOrder(pickingFor, counter)}
        onClose={() => setPickingFor(null)}
      />
    </div>
  );
}
