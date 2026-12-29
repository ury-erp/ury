import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { applyTableOccupancyUpdate, canCaptainTransfer, canTableTransfer, isUserRestrictedFromTableOrders, subscribeTableOccupancy, type TableOccupancyUpdate } from '@ury/core';
import { showToast } from '@ury/ui';
import { DINE_IN } from '../../data/order-types';
import { t } from '../../i18n';
import { resolvePrintFormat } from '../../lib/invoice-api';
import { captainTransfer, fetchInvoiceByName, getTableOrder, tableTransfer } from '../../lib/order-api';
import { openPrintWindow, printOrder } from '../../lib/print';
import {
  checkTableReservation,
  createTableReservation,
  getActiveReservations,
  getBranchReservationSettings,
  getRooms,
  getTableCount,
  getTables,
  getVacantTablesForBranch,
  mergeTablesBatch,
  unmergeTables,
  type BranchReservationSettings,
  type Room,
  type Table,
  type TableReservation,
} from '../../lib/table-api';
import { resolveAttentionThreshold, useAttentionClock } from '../../lib/table-attention';
import { filterOperationalTables, formatReservationTime, getMergeGroupMembers, isReservationLockWindowActive, sortTablesByMergeGroups } from '../../lib/table-utils';
import type { ReservationFormData } from '../../components/TableReservationDialog';
import { isCartDirty, usePOSStore } from '../../store/pos-store';
import { useRootStore } from '../../store/root-store';
import { markBillPrinted } from './useBill';
import { openTableBills } from './useOpenBills';

/**
 * Brings the cart up to date after a server action on the bill it holds.
 * `keepTable: false` takes the table from the invoice (after a transfer).
 */
export async function refreshCartBill(name: string, { keepTable = true }: { keepTable?: boolean } = {}): Promise<void> {
  try {
    if (usePOSStore.getState().savedInvoice?.name !== name) return;
    const doc = await fetchInvoiceByName(name);
    const state = usePOSStore.getState();
    if (!doc?.name || state.savedInvoice?.name !== name) return;
    if (doc.docstatus === 2) {
      state.resetOrderState();
    } else if (!isCartDirty(state)) {
      state.loadSavedInvoice(doc, keepTable ? { table: state.selectedTable, room: state.selectedRoom } : undefined);
    }
  } catch (error) {
    // The action itself succeeded; the next send is refused as stale if this was missed.
    console.error('Failed to refresh bill:', error);
  }
}

/** Rooms, their tables and counts, kept live by occupancy events. */
export function useFloor(branch: string | null) {
  const [rooms, setRooms] = useState<Room[]>([]);
  const [selectedRoom, setSelectedRoom] = useState<string | null>(null);
  const [tables, setTables] = useState<Table[]>([]);
  const [tablesCache, setTablesCache] = useState<Record<string, Table[]>>({});
  const [loadingRooms, setLoadingRooms] = useState(false);
  const [loadingTables, setLoadingTables] = useState(false);
  const [roomCounts, setRoomCounts] = useState<Record<string, number>>({});
  const [error, setError] = useState<string | null>(null);

  const persistRoomCounts = useCallback((counts: Record<string, number>) => {
    if (!branch) return;
    sessionStorage.setItem(`ury_room_counts_${branch}`, JSON.stringify(counts));
  }, [branch]);

  useEffect(() => {
    async function fetchRooms() {
      if (!branch) return;
      setLoadingRooms(true);
      setError(null);

      try {
        const sessionKey = `ury_rooms_${branch}`;
        const fetchedRooms = await getRooms(branch);
        setRooms(fetchedRooms);
        setSelectedRoom((prev) =>
          prev && fetchedRooms.some((room) => room.name === prev)
            ? prev
            : (fetchedRooms[0]?.name ?? null)
        );
        sessionStorage.setItem(sessionKey, JSON.stringify(fetchedRooms));
      } catch (e) {
        console.error(e);
        setError(t('tables.failed_to_load_rooms'));
      } finally {
        setLoadingRooms(false);
      }
    }

    fetchRooms();
  }, [branch]);

  useEffect(() => {
    if (!branch || rooms.length === 0) return;
    const cacheKey = `ury_room_counts_${branch}`;
    const cachedCounts = sessionStorage.getItem(cacheKey);
    if (cachedCounts) {
      try {
        setRoomCounts(JSON.parse(cachedCounts) as Record<string, number>);
      } catch {
        sessionStorage.removeItem(cacheKey);
      }
    }

    async function fetchRoomCounts() {
      try {
        const counts = await Promise.all(
          rooms.map((room) => getTableCount(room.name, room.branch))
        );
        const nextCounts = rooms.reduce((acc, room, index) => {
          acc[room.name] = counts[index];
          return acc;
        }, {} as Record<string, number>);
        setRoomCounts(nextCounts);
        persistRoomCounts(nextCounts);
      } catch (error) {
        console.error('Failed to load room counts', error);
      }
    }

    fetchRoomCounts();
  }, [branch, rooms, persistRoomCounts]);

  const loadTables = useCallback(
    async (roomName: string, options?: { useCache?: boolean }) => {
      if (!roomName) return;
      setError(null);

      const shouldUseCache = options?.useCache !== false;
      if (shouldUseCache && tablesCache[roomName]) {
        setTables(sortTablesByMergeGroups(tablesCache[roomName]));
        setLoadingTables(false);
        return;
      }

      setLoadingTables(true);
      try {
        const fetchedTables = await getTables(roomName);
        // Disabled free tables never render on the operational floor grid;
        // disabled occupied tables stay so their open orders can be settled.
        const visibleTables = filterOperationalTables(fetchedTables);
        const sortedTables = sortTablesByMergeGroups(visibleTables);
        setTables(sortedTables);
        setTablesCache((prev) => ({ ...prev, [roomName]: sortedTables }));
      } catch (e) {
        console.error(e);
        setError(t('tables.failed_to_load_tables'));
        setTables([]);
      } finally {
        setLoadingTables(false);
      }
    },
    [tablesCache]
  );

  useEffect(() => {
    if (!selectedRoom) return;
    loadTables(selectedRoom);
  }, [selectedRoom, loadTables]);

  const tablesRef = useRef<Table[]>([]);
  const loadTablesRef = useRef(loadTables);

  useEffect(() => {
    tablesRef.current = tables;
  }, [tables]);

  useEffect(() => {
    loadTablesRef.current = loadTables;
  }, [loadTables]);

  useEffect(() => {
    if (!selectedRoom) return;

    const handleOccupancyUpdate = (payload: TableOccupancyUpdate) => {
      if (payload.restaurant_room === selectedRoom) {
        const result = applyTableOccupancyUpdate(tablesRef.current, payload);
        if (!result.found) {
          void loadTablesRef.current(selectedRoom, { useCache: false });
        } else if (result.changed) {
          const nextTables = sortTablesByMergeGroups(filterOperationalTables(result.tables));
          tablesRef.current = nextTables;
          setTables(nextTables);
        }
      }

      setTablesCache((previous) => {
        const cached = previous[payload.restaurant_room];
        if (!cached) return previous;
        const result = applyTableOccupancyUpdate(cached, payload);
        if (!result.found) {
          const nextCache = { ...previous };
          delete nextCache[payload.restaurant_room];
          return nextCache;
        }
        if (!result.changed) return previous;
        return {
          ...previous,
          [payload.restaurant_room]: sortTablesByMergeGroups(filterOperationalTables(result.tables)),
        };
      });
    };

    const reconcile = () => {
      void loadTablesRef.current(selectedRoom, { useCache: false });
    };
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
  }, [selectedRoom]);

  /** Picking the room already shown reloads it. */
  const selectRoom = (roomName: string) => {
    if (roomName === selectedRoom) {
      loadTables(roomName, { useCache: false });
      return;
    }

    setSelectedRoom(roomName);

    if (tablesCache[roomName]) {
      setTables(sortTablesByMergeGroups(tablesCache[roomName]));
      setLoadingTables(false);
    } else {
      setLoadingTables(true);
      setTables([]);
    }
  };

  const reload = useCallback(async () => {
    if (selectedRoom) await loadTables(selectedRoom, { useCache: false });
  }, [selectedRoom, loadTables]);

  return { rooms, selectedRoom, selectRoom, tables, roomCounts, loadingRooms, loadingTables, error, loadTables, reload };
}

/** Attention badge inputs: one clock for the whole floor, so cards stay timer-free. */
export function useTableAttention(tableAttention: Parameters<typeof resolveAttentionThreshold>[0]) {
  const clock = useAttentionClock();
  return {
    attentionThresholdMinutes: resolveAttentionThreshold(tableAttention),
    serverTimeOffsetMs: clock.serverTimeOffsetMs,
    nowMs: clock.nowMs,
  };
}

/** Reservation settings, the polled reservation list and the per-table lock/upcoming maps. */
export function useReservations(branch: string | null) {
  const [settings, setSettings] = useState<BranchReservationSettings | null>(null);
  const [list, setList] = useState<TableReservation[]>([]);

  useEffect(() => {
    setSettings(null);
    if (!branch) return;
    let isMounted = true;
    getBranchReservationSettings(branch)
      .then((next) => {
        if (isMounted) setSettings(next);
      })
      .catch((err) => {
        console.error('Failed to load branch reservation settings', err);
        if (isMounted) setSettings(null);
      });
    return () => {
      isMounted = false;
    };
  }, [branch]);

  // Periodic polling for active reservations so buffer windows and status transitions reflect in real time
  useEffect(() => {
    if (!branch) return;
    let isMounted = true;

    const fetchReservations = async () => {
      if (!isMounted) return;
      try {
        const res = await getActiveReservations(branch);
        if (isMounted && res) {
          setList(res);
        }
      } catch {
        // Polling failure ignored
      }
    };

    fetchReservations();
    const intervalId = setInterval(fetchReservations, 15000);

    return () => {
      isMounted = false;
      clearInterval(intervalId);
    };
  }, [branch]);

  // Informational toast when a table enters its reservation buffer window
  const notifiedRef = useRef<Set<string>>(new Set());
  useEffect(() => {
    if (!list || list.length === 0) return;

    for (const res of list) {
      if (res.is_lock_window_active && res.status === 'Confirmed' && res.reserved_table) {
        const key = `${res.name || res.reserved_table}_${res.reserved_at}`;
        if (!notifiedRef.current.has(key)) {
          notifiedRef.current.add(key);
          const timeStr = formatReservationTime(res.reserved_at);
          showToast.warning(
            t('tables.reserved_choose_another', { table: res.reserved_table, time: timeStr })
          );
        }
      }
    }
  }, [list]);

  const { lockedByTable, upcomingByTable } = useMemo(() => {
    const lockMap = new Map<string, TableReservation>();
    const upcomingMap = new Map<string, TableReservation>();

    for (const res of list) {
      const isLockActive =
        isReservationLockWindowActive(res, settings?.buffer_time) ||
        (res.is_lock_window_active && res.status === 'Confirmed');
      if (isLockActive && res.status === 'Confirmed') {
        lockMap.set(res.reserved_table, res);
      } else {
        if (!upcomingMap.has(res.reserved_table)) {
          upcomingMap.set(res.reserved_table, res);
        }
      }
    }

    return { lockedByTable: lockMap, upcomingByTable: upcomingMap };
  }, [list, settings?.buffer_time]);

  return {
    enabled: Boolean(settings && Number(settings.enable_reservation) === 1),
    bufferTime: settings?.buffer_time,
    lockedByTable,
    upcomingByTable,
  };
}

/** Table and captain transfer of a table's open (unprinted) order. */
export function useTableTransfers({
  branch,
  onChanged,
}: {
  branch: string | null;
  onChanged?: (invoiceName: string) => void | Promise<void>;
}) {
  const [source, setSource] = useState<Table | null>(null);
  const [invoiceName, setInvoiceName] = useState<string | null>(null);
  const [destinations, setDestinations] = useState<Table[]>([]);
  const [loading, setLoading] = useState(false);
  const [captain, setCaptain] = useState<{ invoiceName: string; currentCaptain: string } | null>(null);

  const validateActiveTableOrder = async (tableName: string) => {
    const orderResponse = await getTableOrder(tableName);
    const invoice = orderResponse.message;

    if (!invoice?.name) {
      throw new Error(t('tables.no_active_order'));
    }
    if (invoice.invoice_printed === 1) {
      throw new Error(t('tables.order_already_billed'));
    }

    return invoice;
  };

  const close = () => {
    setSource(null);
    setInvoiceName(null);
    setDestinations([]);
  };

  const open = async (table: Table) => {
    if (!branch) {
      showToast.error(t('tables.transfer_failed'));
      return;
    }

    setSource(table);
    setInvoiceName(null);
    setDestinations([]);
    setLoading(true);

    try {
      const invoice = await validateActiveTableOrder(table.name);
      const vacant = await getVacantTablesForBranch(branch, table.name);
      setDestinations(vacant);
      setInvoiceName(invoice.name);
    } catch (error) {
      close();
      showToast.error(error instanceof Error ? error.message : t('tables.transfer_failed'));
    } finally {
      setLoading(false);
    }
  };

  const openCaptain = async (tableName: string) => {
    try {
      const invoice = await validateActiveTableOrder(tableName);
      if (!invoice.waiter) {
        throw new Error(t('tables.no_active_order'));
      }
      setCaptain({ invoiceName: invoice.name, currentCaptain: invoice.waiter });
    } catch (error) {
      showToast.error(error instanceof Error ? error.message : t('tables.transfer_failed'));
    }
  };

  const confirm = async (newTable: string) => {
    if (!source || !invoiceName) return;

    try {
      await tableTransfer(source.name, newTable, invoiceName);
      await refreshCartBill(invoiceName, { keepTable: false });
      await onChanged?.(invoiceName);
      showToast.success(t('tables.transfer_success'));
    } catch (error) {
      showToast.error(error instanceof Error ? error.message : t('tables.transfer_failed'));
      throw error;
    }
  };

  const confirmCaptain = async (newCaptain: string) => {
    if (!captain) return;

    try {
      await captainTransfer(captain.currentCaptain, newCaptain, captain.invoiceName);
      await refreshCartBill(captain.invoiceName);
      await onChanged?.(captain.invoiceName);
      showToast.success(t('tables.captain_transfer_success'));
    } catch (error) {
      showToast.error(error instanceof Error ? error.message : t('tables.transfer_failed'));
      throw error;
    }
  };

  return {
    source,
    destinations,
    loading,
    open,
    close,
    confirm,
    captain,
    openCaptain,
    closeCaptain: () => setCaptain(null),
    confirmCaptain,
  };
}

export type TableTransfers = ReturnType<typeof useTableTransfers>;

/** Everything a floor screen does with a table: open, print, merge, transfer, reserve. */
export function useTableActions({
  floor,
  reservations,
}: {
  floor: ReturnType<typeof useFloor>;
  reservations: ReturnType<typeof useReservations>;
}) {
  const { posProfile, setSelectedTable, setSelectedOrderType } = usePOSStore();
  const user = useRootStore((state) => state.user);
  const branch = posProfile?.branch ?? null;
  const { tables, selectedRoom, loadTables, reload } = floor;

  const showCaptainTransfer = canCaptainTransfer(user, posProfile);
  const hasTableTransferRole = canTableTransfer(user, posProfile);

  const [printingTable, setPrintingTable] = useState<string | null>(null);
  const [mergeSource, setMergeSource] = useState<Table | null>(null);
  const [unmergeSource, setUnmergeSource] = useState<Table | null>(null);
  const [reservationTable, setReservationTable] = useState<Table | null>(null);
  const transfers = useTableTransfers({ branch, onChanged: reload });

  /** Puts a Dine In order for the table in the cart. False when the role or a reservation forbids it. */
  const openTable = async (tableName: string): Promise<boolean> => {
    if (!selectedRoom) return false;

    const enter = () => {
      setSelectedOrderType(DINE_IN);
      setSelectedTable(tableName, selectedRoom);
      return true;
    };
    const refuseReserved = (reservedAt: string) => {
      showToast.error(t('tables.reserved_choose_another', { table: tableName, time: formatReservationTime(reservedAt) }));
      return false;
    };
    const isLocked = (reservation: TableReservation) =>
      (reservation.is_lock_window_active ||
        isReservationLockWindowActive(reservation, reservations.bufferTime)) &&
      reservation.status === 'Confirmed';

    // Check if user is restricted from taking table orders
    if (isUserRestrictedFromTableOrders(user, posProfile)) {
      showToast.error(t('errors.dine_in_restricted') || 'Dine In is not available for your role');
      return false;
    }

    // Check if table has an ongoing active order first
    try {
      const orderResponse = await getTableOrder(tableName);
      const existingInvoice = orderResponse?.message;
      if (
        existingInvoice &&
        existingInvoice.name &&
        existingInvoice.docstatus === 0 &&
        existingInvoice.invoice_printed !== 1
      ) {
        // Ongoing order exists - allow opening/continuing without reservation lock check
        return enter();
      }
    } catch {
      // Continue to check reservation if order fetch failed
    }

    // Check if table is under active reservation lock window
    const activeLock = reservations.lockedByTable.get(tableName);
    if (activeLock && isLocked(activeLock)) return refuseReserved(activeLock.reserved_at);

    try {
      const reservation = await checkTableReservation(tableName);
      if (reservation && isLocked(reservation)) return refuseReserved(reservation.reserved_at);
      return enter();
    } catch {
      return enter();
    }
  };

  const print = async (table: Table) => {
    if (!posProfile) {
      showToast.error(t('tables.pos_profile_not_loaded'));
      return;
    }

    // Before any await, or the browser blocks it.
    const printWindow = openPrintWindow(posProfile);
    setPrintingTable(table.name);
    try {
      const orderResponse = await getTableOrder(table.name);
      let bill: { name?: string; custom_merged_pos_invoice?: string | null } = orderResponse.message ?? {};

      // A printed bill is not returned as the table's order.
      if (!bill.name) {
        const bills = await openTableBills(table.name);
        if (bills.length !== 1) {
          printWindow?.close();
          showToast.error(t(bills.length ? 'tables.several_open_bills' : 'tables.no_active_order'));
          return;
        }
        bill = bills[0];
      }
      const invoiceId = bill.name!;

      await printOrder({
        orderId: invoiceId,
        posProfile,
        printFormat: resolvePrintFormat(bill, posProfile.print_format),
        printWindow,
      });
      markBillPrinted(invoiceId);
      await refreshCartBill(invoiceId);
      showToast.success(t('tables.printed_successfully'));
      await loadTables(table.restaurant_room, { useCache: false });
    } catch (error) {
      showToast.error(error instanceof Error ? error.message : 'Failed to print order');
    } finally {
      setPrintingTable(null);
    }
  };

  const confirmMerge = async (targetNames: string[]) => {
    if (!mergeSource || targetNames.length === 0) return;

    try {
      await mergeTablesBatch(mergeSource.name, targetNames);
      await reload();
      showToast.success(t('tables.merge_success'));
    } catch (error) {
      showToast.error(error instanceof Error ? error.message : t('tables.merge_failed'));
      throw error;
    }
  };

  const confirmUnmerge = async () => {
    if (!unmergeSource) return;

    try {
      await unmergeTables(unmergeSource.name);
      await reload();
      showToast.success(t('tables.unmerge_success'));
    } catch (error) {
      showToast.error(error instanceof Error ? error.message : t('tables.unmerge_failed'));
      throw error;
    }
  };

  const confirmReservation = async (data: ReservationFormData) => {
    if (!reservationTable) return;
    try {
      await createTableReservation({
        table: reservationTable.name,
        customer: data.customer,
        customer_name: data.customer_name,
        customer_phone: data.customer_phone,
        no_of_pax: data.no_of_pax,
        reserved_at: data.reservedAt,
        notes: data.notes,
        branch: branch || undefined,
      });
      showToast.success(t('reservations.reserve_success'));
      await reload();
      setReservationTable(null);
    } catch (error) {
      showToast.error(error instanceof Error ? error.message : t('reservations.reserve_failed'));
      throw error;
    }
  };

  const openTransfer = async (table: Table) => {
    if (getMergeGroupMembers(table, tables).length > 1) {
      showToast.error(t('tables.transfer_not_for_merged'));
      return;
    }
    await transfers.open(table);
  };

  const mergeAvailableTables = useMemo(() => {
    if (!mergeSource) return [];
    const sourceCluster = new Set(getMergeGroupMembers(mergeSource, tables));
    return tables.filter((table) => {
      if (table.name === mergeSource.name) return false;
      if (sourceCluster.has(table.name)) return false;
      if (table.occupied === 1 && mergeSource.occupied === 1) return false;
      return true;
    });
  }, [mergeSource, tables]);

  const unmergeGroupMembers = useMemo(() => {
    if (!unmergeSource) return [];
    return getMergeGroupMembers(unmergeSource, sortTablesByMergeGroups(tables));
  }, [unmergeSource, tables]);

  return {
    showCaptainTransfer,
    canTransfer: (table: Table) =>
      hasTableTransferRole && table.occupied === 1 && getMergeGroupMembers(table, tables).length <= 1,
    openTable,
    print,
    printingTable,
    openMerge: setMergeSource,
    openUnmerge: setUnmergeSource,
    openTransfer,
    openCaptainTransfer: (table: Table) => transfers.openCaptain(table.name),
    openReservation: setReservationTable,
    transfers,
    merge: {
      source: mergeSource,
      availableTables: mergeAvailableTables,
      close: () => setMergeSource(null),
      confirm: confirmMerge,
    },
    unmerge: {
      source: unmergeSource,
      groupMembers: unmergeGroupMembers,
      close: () => setUnmergeSource(null),
      confirm: confirmUnmerge,
    },
    reservation: {
      table: reservationTable,
      close: () => setReservationTable(null),
      confirm: confirmReservation,
    },
  };
}

export type TableActions = ReturnType<typeof useTableActions>;
