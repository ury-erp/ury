import { act, renderHook } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({
  getTableOrder: vi.fn(),
  tableTransfer: vi.fn().mockResolvedValue(undefined),
  captainTransfer: vi.fn(),
  fetchInvoiceByName: vi.fn(),
}));
const tableApi = vi.hoisted(() => ({
  checkTableReservation: vi.fn(),
  getVacantTablesForBranch: vi.fn().mockResolvedValue([]),
}));
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn(), warning: vi.fn() }));
const store = vi.hoisted(() => ({
  state: {
    posProfile: { name: 'P', branch: 'B' },
    savedInvoice: null as { name: string } | null,
    selectedTable: 'T1',
    selectedRoom: 'Hall',
    setSelectedTable: vi.fn(),
    setSelectedOrderType: vi.fn(),
    loadSavedInvoice: vi.fn(),
  },
}));

vi.mock('../../lib/order-api', () => api);
const openBills = vi.hoisted(() => ({ openTableBills: vi.fn() }));
vi.mock('./useOpenBills', () => openBills);
vi.mock('../../lib/table-api', () => tableApi);
vi.mock('../../lib/print', () => ({ openPrintWindow: vi.fn(), printOrder: vi.fn() }));
vi.mock('../../store/pos-store', () => ({
  usePOSStore: Object.assign(() => store.state, { getState: () => store.state }),
  isCartDirty: () => false,
}));
vi.mock('../../store/root-store', () => ({
  useRootStore: (select: (s: unknown) => unknown) => select({ user: { name: 'u', roles: [] } }),
}));
vi.mock('@ury/core', () => ({
  canTableTransfer: () => true,
  canCaptainTransfer: () => false,
  isUserRestrictedFromTableOrders: () => false,
}));
vi.mock('@ury/ui', () => ({ showToast: toast }));
vi.mock('../../i18n', () => ({ t: (key: string) => key }));

import { printOrder } from '../../lib/print';
import { useTableActions, useTableTransfers } from './useTableActions';

const reserved = { reserved_at: '2026-12-30 12:00:00', status: 'Confirmed', is_lock_window_active: true };

const actions = (locked = new Map()) =>
  renderHook(() => useTableActions({
    floor: { tables: [], selectedRoom: 'Hall', loadTables: vi.fn(), reload: vi.fn() } as never,
    reservations: { lockedByTable: locked, bufferTime: 30 } as never,
  })).result;

describe('useTableActions', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    store.state.savedInvoice = null;
    api.getTableOrder.mockResolvedValue({ message: null });
    tableApi.checkTableReservation.mockResolvedValue(null);
  });

  it('refuses a reserved free table but opens one with a running order', async () => {
    const result = actions(new Map([['T1', reserved]]));
    let opened: boolean | undefined;
    await act(async () => { opened = await result.current.openTable('T1'); });
    expect(opened).toBe(false);
    expect(store.state.setSelectedTable).not.toHaveBeenCalled();

    api.getTableOrder.mockResolvedValue({ message: { name: 'INV-1', docstatus: 0, invoice_printed: 0 } });
    await act(async () => { opened = await result.current.openTable('T1'); });
    expect(opened).toBe(true);
    expect(store.state.setSelectedTable).toHaveBeenCalledWith('T1', 'Hall');
  });

  it('prints the already printed bill of a table', async () => {
    openBills.openTableBills.mockResolvedValue([{ name: 'INV-P' }]);
    const result = actions();
    await act(async () => { await result.current.print({ name: 'T1', restaurant_room: 'Hall' } as never); });
    expect(printOrder).toHaveBeenCalledWith(expect.objectContaining({ orderId: 'INV-P' }));
    expect(toast.error).not.toHaveBeenCalled();
  });

  it('takes the new table from the invoice after transferring the bill in the cart', async () => {
    store.state.savedInvoice = { name: 'INV-1' };
    api.getTableOrder.mockResolvedValue({ message: { name: 'INV-1', invoice_printed: 0 } });
    api.fetchInvoiceByName.mockResolvedValue({ name: 'INV-1', docstatus: 0 });
    const { result } = renderHook(() => useTableTransfers({ branch: 'B' }));

    await act(async () => { await result.current.open({ name: 'T1' } as never); });
    await act(async () => { await result.current.confirm('T2'); });

    expect(api.tableTransfer).toHaveBeenCalledWith('T1', 'T2', 'INV-1');
    expect(store.state.loadSavedInvoice).toHaveBeenCalledWith({ name: 'INV-1', docstatus: 0 }, undefined);
  });
});
