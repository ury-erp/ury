import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { isUserRestrictedFromTableOrders } from '@ury/core';
import { Button, ConfirmDialog, Spinner, cn, showToast } from '@ury/ui';
import { DINE_IN } from '../../../data/order-types';
import { t } from '../../../i18n';
import type { Table } from '../../../lib/table-api';
import { isCartDirty, usePOSStore } from '../../../store/pos-store';
import { useRootStore } from '../../../store/root-store';
import type { POSInvoice } from '../../../store/slices/orders-slice';
import { TableActionDialogs } from '../../engine/components/BillActionDialogs';
import { newBill, useBill } from '../../engine/useBill';
import { useMenu } from '../../engine/useMenu';
import { openTableBills } from '../../engine/useOpenBills';
import { useFloor, useReservations, useTableActions, useTableAttention } from '../../engine/useTableActions';
import { CounterBills, TableBillsDialog } from './BillList';
import { BillPanel } from './BillPanel';
import { FloorMenu } from './FloorMenu';
import { FloorPlan } from './FloorPlan';
import { TableActionsDialog } from './TableActionsDialog';

/** What waits for the "discard unsent items" answer. */
type Pending =
  | { kind: 'table'; table: Table }
  | { kind: 'bill'; name: string }
  | { kind: 'counter' }
  | { kind: 'close' };

export default function FloorMode() {
  const navigate = useNavigate();
  const { posProfile, selectedTable, selectedRoom, savedInvoice, activeOrders, isUpdatingOrder, orderLoading, error } =
    usePOSStore();
  const paying = usePOSStore(s => s.isPaying);
  const user = useRootStore(state => state.user);
  const { openBill } = useBill();
  const branch = posProfile?.branch ?? null;
  const menu = useMenu();
  const attention = useTableAttention(posProfile?.tableAttention);
  const reservations = useReservations(branch);
  const floor = useFloor(branch);
  const actions = useTableActions({ floor, reservations });
  const { rooms, tables, roomCounts } = floor;
  const restricted = isUserRestrictedFromTableOrders(user, posProfile);

  const [counter, setCounter] = useState(false);
  const [showMenu, setShowMenu] = useState(false);
  const [picking, setPicking] = useState(false);
  const [actionsFor, setActionsFor] = useState<Table | null>(null);
  const [pending, setPending] = useState<Pending | null>(null);
  const [choices, setChoices] = useState<{ table: string; bills: POSInvoice[] } | null>(null);
  // Only the latest tap may act on a table's bill lookup.
  const lookup = useRef(0);
  // While a bill loads, another tap would be overwritten by it.
  const opening = useRef(false);
  // Remounts the bill panel so each bill starts with its default folding.
  const [billKey, setBillKey] = useState(0);

  const billOpen = counter || Boolean(selectedTable || savedInvoice || activeOrders.length > 0 || isUpdatingOrder);
  const menuShown = showMenu && billOpen;
  const current = tables.find(table => table.name === selectedTable) ?? null;

  // A bill opened elsewhere (Orders, or another mode) brings its room with it.
  const floorRef = useRef(floor);
  floorRef.current = floor;
  useEffect(() => {
    const { selectedRoom: shown, selectRoom } = floorRef.current;
    if (selectedRoom && selectedRoom !== shown && rooms.some(room => room.name === selectedRoom)) {
      selectRoom(selectedRoom);
    }
  }, [selectedRoom, rooms]);

  // Sending, paying or cancelling changes occupancy; do not wait for the realtime event.
  const lastBill = useRef(savedInvoice?.modified);
  useEffect(() => {
    if (lastBill.current === savedInvoice?.modified) return;
    lastBill.current = savedInvoice?.modified;
    void floorRef.current.reload();
  }, [savedInvoice?.modified]);

  const showBill = async (name: string) => {
    lookup.current++;
    opening.current = true;
    // Before the load, so the new bill is not mounted twice.
    setBillKey(key => key + 1);
    // Any discard was confirmed by the tap that led here.
    const result = await openBill(name, { discard: true });
    opening.current = false;
    if (result !== 'ok') {
      showToast.error(t('register.open_bill_failed'));
      return;
    }
    setCounter(false);
    setShowMenu(false);
  };

  const openTable = async (table: Table) => {
    const request = ++lookup.current;
    const before = usePOSStore.getState().activeOrders;
    // A printed bill is not returned as the table's order, so look the bills up first.
    const bills = table.occupied === 1
      ? await openTableBills(table.name).catch(failure => {
          console.error('Failed to fetch the table bills:', failure);
          return [] as POSInvoice[];
        })
      : [];
    if (request !== lookup.current) return;
    const state = usePOSStore.getState();
    // Lines added or a payment started during the lookup must not be lost.
    if (state.isPaying || (state.activeOrders !== before && isCartDirty(state))) return;
    if (bills.length > 1 || Number(bills[0]?.invoice_printed) === 1) {
      if (bills.length > 1) setChoices({ table: table.name, bills });
      else await showBill(bills[0].name);
      return;
    }
    if (!(await actions.openTable(table.name))) return;
    setCounter(false);
    setBillKey(key => key + 1);
    setShowMenu(table.occupied !== 1);
  };

  const openCounter = () => {
    lookup.current++;
    newBill({ discard: true });
    setCounter(true);
    setBillKey(key => key + 1);
    setShowMenu(true);
  };

  const closeBill = () => {
    lookup.current++;
    newBill({ discard: true });
    setCounter(false);
    setShowMenu(false);
  };

  const run = (next: Pending) => {
    if (next.kind === 'table') void openTable(next.table);
    else if (next.kind === 'bill') void showBill(next.name);
    else if (next.kind === 'counter') openCounter();
    else closeBill();
  };

  /** Replacing the cart asks first when it has unsent changes. */
  const request = (next: Pending) => {
    if (opening.current || usePOSStore.getState().isPaying) return;
    if (isCartDirty(usePOSStore.getState())) setPending(next);
    else run(next);
  };

  const pickTable = (table: Table) => {
    if (picking) {
      setPicking(false);
      setActionsFor(table);
      return;
    }
    const state = usePOSStore.getState();
    // The open table keeps its cart; reload it only when nothing would be lost.
    if (state.selectedTable === table.name && state.selectedOrderType === DINE_IN && isCartDirty(state)) return;
    request({ kind: 'table', table });
  };

  const loadFailed = error === 'Failed to load table order';
  // The table's order is not returned once its bill is printed.
  const printedElsewhere = current?.occupied === 1 && !orderLoading && !savedInvoice && activeOrders.length === 0;

  const notice = loadFailed ? (
    <div role="alert" className="p-4 text-center text-sm text-red-700">{t('floor.load_failed')}</div>
  ) : printedElsewhere ? (
    <div className="flex flex-col items-center gap-2 p-4 text-center text-sm text-gray-600">
      <p>{t('floor.printed_bill')}</p>
      <Button variant="outline" className="h-11" onClick={() => navigate('/orders')}>
        {t('floor.open_bills')}
      </Button>
    </div>
  ) : undefined;

  const plan = () => {
    if (floor.loadingRooms || (floor.loadingTables && tables.length === 0)) {
      return <Spinner message={t('common.loading_tables')} />;
    }
    if (floor.error) {
      return (
        <div role="alert" className="flex flex-col items-center gap-3 p-6 text-red-700">
          <p>{floor.error}</p>
          {floor.selectedRoom && (
            <Button variant="outline" className="h-11" onClick={() => void floor.reload()}>
              {t('common.retry')}
            </Button>
          )}
        </div>
      );
    }
    if (rooms.length === 0) return <p className="p-6 text-center text-gray-600">{t('tables.no_rooms_for_branch')}</p>;
    if (tables.length === 0) return <p className="p-6 text-center text-gray-600">{t('tables.no_tables_found')}</p>;
    return (
      <FloorPlan
        tables={tables}
        selected={selectedTable}
        disabled={paying || (restricted && !picking)}
        disabledReason={paying ? t('errors.payment_in_progress') : t('errors.dine_in_restricted')}
        reservations={reservations}
        attention={attention}
        onPick={pickTable}
      />
    );
  };

  return (
    <div data-testid="mode-floor" className="flex min-h-0 w-full flex-1 overflow-hidden bg-gray-50">
      <div className="flex min-h-0 min-w-0 flex-1 flex-col">
        {menuShown ? (
          <FloorMenu menu={menu} onBack={() => setShowMenu(false)} />
        ) : (
          <div className="flex min-h-0 flex-1 flex-col gap-2 p-3">
            <div className="flex flex-wrap items-center gap-2">
              <div className="flex min-w-0 flex-1 gap-2 overflow-x-auto p-0.5">
                {rooms.map(room => (
                  <Button
                    key={room.name}
                    variant="outline"
                    aria-pressed={floor.selectedRoom === room.name}
                    className={cn(
                      'h-11 shrink-0 gap-2',
                      floor.selectedRoom === room.name && 'border-primary-600 bg-primary-50 text-primary-700',
                    )}
                    onClick={() => floor.selectRoom(room.name)}
                  >
                    {room.name}
                    {typeof roomCounts[room.name] === 'number' && (
                      <span className="rounded-full bg-gray-100 px-2 text-xs">{roomCounts[room.name]}</span>
                    )}
                  </Button>
                ))}
              </div>
              <Button
                variant="outline"
                className={cn('h-11', picking && 'border-primary-600 bg-primary-50 text-primary-700')}
                aria-pressed={picking}
                disabled={paying}
                onClick={() => setPicking(!picking)}
              >
                {t('tables.table_actions')}
              </Button>
              <Button variant="outline" className="h-11" disabled={paying} onClick={() => navigate('/orders')}>
                {t('floor.open_bills')}
              </Button>
              <Button className="h-11" disabled={paying} onClick={() => request({ kind: 'counter' })}>
                {t('floor.counter_order')}
              </Button>
            </div>
            {restricted && <p role="status" className="text-sm text-amber-700">{t('errors.dine_in_restricted')}</p>}
            {picking && <p role="status" className="text-sm text-primary-700">{t('floor.table_actions_hint')}</p>}
            {plan()}
          </div>
        )}
      </div>

      {billOpen ? (
        <BillPanel
          key={billKey}
          menu={menu}
          onClose={() => request({ kind: 'close' })}
          onAddItems={menuShown ? undefined : () => setShowMenu(true)}
          onTableActions={current ? () => setActionsFor(current) : undefined}
          notice={notice}
        />
      ) : (
        <CounterBills onOpen={name => request({ kind: 'bill', name })} />
      )}

      {actionsFor && (
        <TableActionsDialog
          table={actionsFor}
          tables={tables}
          actions={actions}
          reservationsEnabled={reservations.enabled}
          onClose={() => setActionsFor(null)}
        />
      )}
      {choices && (
        <TableBillsDialog
          table={choices.table}
          bills={choices.bills}
          onClose={() => setChoices(null)}
          onOpen={name => {
            setChoices(null);
            request({ kind: 'bill', name });
          }}
        />
      )}
      <TableActionDialogs actions={actions} />
      <ConfirmDialog
        open={pending !== null}
        onOpenChange={open => {
          if (!open) setPending(null);
        }}
        title={t('register_extras.discard_title')}
        description={t('register_extras.discard_description')}
        cancelLabel={t('common.cancel')}
        confirmLabel={t('register_extras.discard_confirm')}
        confirmVariant="danger"
        onConfirm={() => {
          setPending(null);
          if (pending) run(pending);
        }}
      />
    </div>
  );
}
