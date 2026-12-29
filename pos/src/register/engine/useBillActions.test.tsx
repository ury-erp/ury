import { act, renderHook, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const api = vi.hoisted(() => ({
  splitBill: vi.fn(),
  cancelOrder: vi.fn().mockResolvedValue(undefined),
  reprintKot: vi.fn(),
  reduceOrderItemQty: vi.fn().mockResolvedValue({ cancel_kot_names: ['KOT-1'] }),
  isOrderTypeNotAllowedError: vi.fn(() => false),
  isLastItemCannotBeRemovedError: vi.fn(() => false),
  fetchInvoiceByName: vi.fn(),
  getTableOrder: vi.fn(),
  tableTransfer: vi.fn(),
  captainTransfer: vi.fn(),
}));
const bills = vi.hoisted(() => ({ markBillPrinted: vi.fn(), requireReprint: vi.fn() }));
const print = vi.hoisted(() => ({ openPrintWindow: vi.fn(() => null), printOrder: vi.fn() }));
const toast = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn(), warning: vi.fn() }));
const store = vi.hoisted(() => ({
  state: {
    posProfile: { name: 'P', branch: 'B', print_format: 'F' } as Record<string, unknown>,
    savedInvoice: null as { name: string; table?: string } | null,
    selectedTable: null,
    selectedRoom: null,
    loadSavedInvoice: vi.fn(),
    resetOrderState: vi.fn(),
  },
  dirty: false,
}));

vi.mock('../../lib/order-api', () => api);
vi.mock('../../lib/print', () => print);
vi.mock('./useBill', () => bills);
vi.mock('../../lib/invoice-api', () => ({
  isMergedBill: (b: { custom_merged_pos_invoice?: string | null }) => Boolean(b.custom_merged_pos_invoice),
  resolvePrintFormat: () => 'F',
  getCombinedOrderTotals: vi.fn(),
}));
vi.mock('../../store/pos-store', () => ({
  usePOSStore: Object.assign(() => store.state, { getState: () => store.state }),
  isCartDirty: () => store.dirty,
}));
vi.mock('../../store/root-store', () => ({
  useRootStore: (select: (s: unknown) => unknown) => select({ user: { name: 'u', roles: [] } }),
}));
vi.mock('@ury/core', () => ({
  call: { get: vi.fn().mockResolvedValue({ message: { has_permission: true } }) },
  canTableTransfer: () => true,
  canCaptainTransfer: () => false,
  parseFrappeError: (e: Error) => e?.message,
}));
vi.mock('@ury/ui', () => ({ showToast: toast }));
vi.mock('../../i18n', () => ({ t: (key: string) => key }));

import { useBillActions, type BillTarget } from './useBillActions';

const bill: BillTarget = {
  name: 'INV-1', status: 'Draft', invoice_printed: 1, order_type: 'Dine In', restaurant_table: 'T1',
};
const items = [{ name: 'row', item_name: 'Tea', qty: 2, rate: 5, amount: 10 }];

describe('useBillActions', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    store.state.savedInvoice = null;
    store.dirty = false;
    api.fetchInvoiceByName.mockResolvedValue({ name: 'INV-1', docstatus: 0 });
  });

  it('gives a reason for each unavailable action', async () => {
    const { result } = renderHook(() => useBillActions(
      { ...bill, custom_merged_pos_invoice: 'INV-2' }, { items },
    ));
    await waitFor(() => expect(result.current.cancel.allowed).toBe(true));

    expect(result.current.merge).toMatchObject({ allowed: false, reason: 'bill_actions.already_merged' });
    expect(result.current.reduceQty.reason).toBe('errors.merged_bill_locked');
    expect(result.current.reprintKot.reason).toBe('bill_actions.no_reprint_printer');
    expect(result.current.transferTable.reason).toBe('tables.order_already_billed');
    expect(result.current.transferCaptain.reason).toBe('bill_actions.no_captain_role');
  });

  it('blocks server copy actions while the cart has unsent changes', () => {
    const { result } = renderHook(() => useBillActions(bill, { items, unsent: true }));
    for (const key of ['print', 'split', 'merge', 'reduceQty', 'transferTable'] as const) {
      expect(result.current[key]).toMatchObject({ allowed: false, reason: 'errors.unsent_changes' });
    }
  });

  it('opens the print window on the click and reloads the cart bill by name', async () => {
    store.state.savedInvoice = { name: 'INV-1' };
    const onPrinted = vi.fn();
    const { result } = renderHook(() => useBillActions(bill, { items, onPrinted }));

    await act(async () => {
      const printing = result.current.print.run();
      expect(print.openPrintWindow).toHaveBeenCalled();
      await printing;
    });

    expect(api.fetchInvoiceByName).toHaveBeenCalledWith('INV-1');
    expect(store.state.loadSavedInvoice).toHaveBeenCalled();
    expect(onPrinted).toHaveBeenCalled();
  });

  it('does not report a print that failed', async () => {
    print.printOrder.mockRejectedValueOnce(new Error('blocked'));
    const onPrinted = vi.fn();
    const { result } = renderHook(() => useBillActions(bill, { items, onPrinted }));
    await act(async () => { await result.current.print.run(); });

    expect(toast.error).toHaveBeenCalledWith('errors.print_failed');
    expect(onPrinted).not.toHaveBeenCalled();
  });

  it('needs a reason to cancel, and empties a cart holding the cancelled bill', async () => {
    store.state.savedInvoice = { name: 'INV-1' };
    api.fetchInvoiceByName.mockResolvedValue({ name: 'INV-1', docstatus: 2 });
    const { result } = renderHook(() => useBillActions(bill, { items }));

    await act(async () => { await result.current.dialogs.cancel.confirm(); });
    expect(api.cancelOrder).not.toHaveBeenCalled();

    act(() => result.current.dialogs.cancel.setReason('wrong order'));
    await act(async () => { await result.current.dialogs.cancel.confirm(); });
    expect(api.cancelOrder).toHaveBeenCalledWith('INV-1', 'wrong order');
    expect(store.state.resetOrderState).toHaveBeenCalled();
  });

  it('reduces a saved row by one, keeping fractions', async () => {
    const { result } = renderHook(() => useBillActions(bill, { items }));
    await act(async () => { await result.current.reduceQty.run({ name: 'row', item_name: 'Tea', qty: 1.5 }); });
    expect(api.reduceOrderItemQty).toHaveBeenCalledWith('INV-1', 'row', 0.5);
  });

  it('requires a reprint after reducing or splitting a printed bill', async () => {
    api.splitBill.mockResolvedValue({ new_invoice: 'INV-2' });
    const { result } = renderHook(() => useBillActions(bill, { items }));
    await act(async () => { await result.current.reduceQty.run(items[0]); });
    await act(async () => { await result.current.dialogs.split.confirm({ itemsToMove: [{ name: 'row', qty: 1 }] }); });
    expect(bills.requireReprint.mock.calls).toEqual([['INV-1'], ['INV-1']]);

    bills.requireReprint.mockClear();
    const unprinted = renderHook(() => useBillActions({ ...bill, invoice_printed: 0 }, { items }));
    await act(async () => { await unprinted.result.current.dialogs.split.confirm({ itemsToMove: [{ name: 'row', qty: 1 }] }); });
    expect(bills.requireReprint).not.toHaveBeenCalled();
  });
});
