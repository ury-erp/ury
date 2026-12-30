import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { AlertTriangle, Square } from 'lucide-react';
import { Button, Spinner, showToast } from '@ury/ui';
import { useCaptainContext } from '../hooks/useCaptainContext';
import { usePOSStore } from '../../store/pos-store';
import { applyTableOccupancyUpdate, subscribeTableOccupancy, type TableOccupancyUpdate } from '@ury/core';
import {
  resolveAttentionThreshold,
  useAttentionClock,
} from '../../lib/table-attention';
import {
  getRooms,
  getTables,
  mergeTablesBatch,
  unmergeTables,
  type Room,
  type Table,
} from '../../lib/table-api';
import { getMergeGroupMembers, sortTablesByMergeGroups, filterOperationalTables } from '../../lib/table-utils';
import {
  getActiveTableOrders,
  getUserFullNames,
  type ActiveTableOrder,
} from '../lib/captain-table-api';
import CaptainTableCard, {
  type CaptainTableOwnership,
} from '../components/CaptainTableCard';
import TableMergeDialog from '../../components/TableMergeDialog';
import TableUnmergeDialog from '../../components/TableUnmergeDialog';
import CounterDialog from '../components/CounterDialog';
import { lastCounter, rememberCounter } from '../lib/last-counter';
import { getErrorMessage } from '../../../../lib/errorMessage';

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

  // Attention threshold (sa-v3-captain-app-parity/GAPS.md Gap 4): reuses the
  // existing POS Profile `table_attention_time` field (already surfaced as
  // `tableAttention` by getCombinedPosProfile and already consumed by the
  // "Table Turnaround Delay" report) via the shared pos-store's cached
  // `posProfile` — no separate API call needed. `posProfile` is populated by
  // `CaptainRouteGuard`'s `fetchPosProfile()` call, which wraps this screen.
  const { posProfile, selectCounter } = usePOSStore();
  const attentionThresholdMinutes = resolveAttentionThreshold(posProfile?.tableAttention);

  // Attention/elapsed clock, shared with the main POS tables grid (see
  // `lib/table-attention.ts`): "now" is anchored to the SITE's timezone via a
  // one-shot offset from the existing `ury.ury.api.ury_server_time` endpoint
  // (safe fallback: 0, i.e. trust the device clock), then ticked at least
  // every 30 s and immediately when the tab becomes visible again — the
  // elapsed labels and attention badges keep moving on their own instead of
  // freezing at whatever the clock said on the last data refresh. The offset
  // fetch, interval, and visibility listener are created exactly once per
  // mount and torn down on unmount; individual cards stay timer-free.
  const attentionClock = useAttentionClock();

  const [selectedRoom, setSelectedRoom] = useState<string | null>(null);
  const [branchRooms, setBranchRooms] = useState<Room[]>([]);
  const [roomsLoading, setRoomsLoading] = useState(false);
  const [tables, setTables] = useState<Table[]>([]);
  const [activeOrders, setActiveOrders] = useState<Map<string, ActiveTableOrder>>(new Map());
  const [ownerNames, setOwnerNames] = useState<Map<string, string>>(new Map());
  const [tablesLoading, setTablesLoading] = useState(false);
  const [tablesError, setTablesError] = useState<string | null>(null);
  // Table whose new order is waiting for a counter to be chosen.
  const [pickingFor, setPickingFor] = useState<string | null>(null);

  // Table-level merge/unmerge overflow menu (sa-v3-captain-app-parity/GAPS.md
  // Gap 3) — same state shape as the main POS's Table.tsx.
  const [menuOpenForTable, setMenuOpenForTable] = useState<string | null>(null);
  const [mergeSourceTable, setMergeSourceTable] = useState<Table | null>(null);
  const [unmergeSourceTable, setUnmergeSourceTable] = useState<Table | null>(null);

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

  const handleMergeConfirm = async (targetNames: string[]) => {
    if (!mergeSourceTable || targetNames.length === 0) return;
    try {
      await mergeTablesBatch(mergeSourceTable.name, targetNames);
      if (selectedRoom) await loadTables(selectedRoom);
      showToast.success('Tables merged');
    } catch (error) {
      showToast.error(error instanceof Error ? error.message : 'Failed to merge tables');
      throw error;
    }
  };

  const handleUnmergeConfirm = async () => {
    if (!unmergeSourceTable) return;
    try {
      await unmergeTables(unmergeSourceTable.name);
      if (selectedRoom) await loadTables(selectedRoom);
      showToast.success('Tables unmerged');
    } catch (error) {
      showToast.error(error instanceof Error ? error.message : 'Failed to unmerge tables');
      throw error;
    }
  };

  const mergeAvailableTables = useMemo(() => {
    if (!mergeSourceTable) return [];
    const sourceCluster = new Set(getMergeGroupMembers(mergeSourceTable, tables));
    return tables.filter((candidate) => {
      if (candidate.name === mergeSourceTable.name) return false;
      if (sourceCluster.has(candidate.name)) return false;
      if (candidate.occupied === 1 && mergeSourceTable.occupied === 1) return false;
      return true;
    });
  }, [mergeSourceTable, tables]);

  const unmergeGroupMembers = useMemo(() => {
    if (!unmergeSourceTable) return [];
    return getMergeGroupMembers(unmergeSourceTable, tables);
  }, [unmergeSourceTable, tables]);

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
      navigate(`/pos/order/table/${tableName}`);
    } catch (err) {
      showToast.error(getErrorMessage(err, 'Failed to load the counter'));
    }
  };

  const startNewOrder = (tableName: string) => {
    const counters = context?.counters ?? [];
    if (counters.length > 1) setPickingFor(tableName);
    else openNewOrder(tableName, counters[0]);
  };

  const handleTableTap = (table: Table, order: ActiveTableOrder | undefined) => {
    const ownership = resolveOwnership(table, order);

    if (ownership === 'free' && !order) {
      startNewOrder(table.name);
      return;
    }

    if (ownership === 'free' || ownership === 'mine') {
      navigate(`/pos/order/table/${table.name}`);
      return;
    }

    // Occupied by someone else (or occupancy with no resolvable owner):
    // elevated/transfer access overrides the base restriction.
    if (canAccessOtherCaptainsTables) {
      navigate(`/pos/order/table/${table.name}`);
      return;
    }

    const ownerName = order ? ownerNames.get(order.waiter) ?? order.waiter : null;
    showToast.error(ownerName ? `Assigned to ${ownerName}` : 'This table is occupied');
  };

  const isLoading = contextLoading || (roomsLoading && branchRooms.length === 0);
  const error = contextError;

  if (isLoading) {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <Spinner message="Loading captain context..." />
      </div>
    );
  }

  if (error) {
    return (
      <div className="flex min-h-screen items-center justify-center p-6">
        <div className="text-center">
          <AlertTriangle className="mx-auto mb-3 h-8 w-8 text-destructive" />
          <h2 className="mb-1 text-lg font-semibold text-foreground">Unable to load tables</h2>
          <p className="text-sm text-muted-foreground">{error}</p>
        </div>
      </div>
    );
  }

  return (
    <div className="flex min-h-screen flex-col bg-muted">
      <div className="sticky top-0 z-10 border-b border-border bg-card p-3">
        <div className="flex items-center justify-between gap-2">
          <h1 className="text-lg font-bold text-foreground">Tables</h1>
          <Button variant="ghost" size="sm" onClick={refresh}>
            Refresh
          </Button>
        </div>

        {branchRooms.length > 0 && (
          <div className="relative">
            <div className="mt-2 flex gap-2 overflow-x-auto pb-1 [scrollbar-width:none] [-ms-overflow-style:none] [&::-webkit-scrollbar]:hidden">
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
            <div className="pointer-events-none absolute inset-y-0 end-0 w-8 bg-gradient-to-l from-card to-transparent" />
          </div>
        )}
      </div>

      <div className="flex-1 p-3">
        {branchRooms.length === 0 ? (
          <div className="flex h-full flex-col items-center justify-center gap-2 py-16 text-text-tertiary">
            <AlertTriangle className="h-8 w-8" />
            <p className="text-sm">No rooms available for your account.</p>
          </div>
        ) : tablesError ? (
          <div className="flex h-full flex-col items-center justify-center gap-2 py-16 text-destructive">
            <AlertTriangle className="h-8 w-8" />
            <p className="text-sm">{tablesError}</p>
          </div>
        ) : tablesLoading ? (
          <Spinner message="Loading tables..." />
        ) : tableGroups.length === 0 ? (
          <div className="flex h-full flex-col items-center justify-center gap-2 py-16 text-text-tertiary">
            <Square className="h-8 w-8" />
            <p className="text-sm">No tables found in this room.</p>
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
                  onTap={() => handleTableTap(table, order)}
                  attentionThresholdMinutes={attentionThresholdMinutes}
                  nowMs={attentionClock.nowMs}
                  showTableActions
                  menuOpen={menuOpenForTable === table.name}
                  onMenuOpenChange={(open) => setMenuOpenForTable(open ? table.name : null)}
                  onMerge={() => setMergeSourceTable(table)}
                  onUnmerge={() => setUnmergeSourceTable(table)}
                />
              );
            })}
          </div>
        )}
      </div>

      <TableMergeDialog
        open={mergeSourceTable !== null}
        onOpenChange={(open) => {
          if (!open) setMergeSourceTable(null);
        }}
        sourceTable={mergeSourceTable}
        availableTables={mergeAvailableTables}
        onConfirm={handleMergeConfirm}
      />

      <TableUnmergeDialog
        open={unmergeSourceTable !== null}
        onOpenChange={(open) => {
          if (!open) setUnmergeSourceTable(null);
        }}
        sourceTable={unmergeSourceTable}
        groupMembers={unmergeGroupMembers}
        onConfirm={handleUnmergeConfirm}
      />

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
