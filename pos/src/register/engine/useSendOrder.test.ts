import { act, renderHook } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const h = vi.hoisted(() => ({ syncOrder: vi.fn(), error: vi.fn(), success: vi.fn() }));

vi.mock('@ury/core', async () => ({
  ...(await vi.importActual<object>('../../../../packages/core/src/utils/sendGuard')),
  call: { get: vi.fn(), post: vi.fn() },
  storage: { setItem: vi.fn(), getItem: vi.fn() },
  siteCurrencyCode: () => null,
  currencyDisplaySymbol: () => '',
  parseFrappeError: (_: unknown, fallback: string) => fallback,
}));
vi.mock('@ury/ui', () => ({ showToast: { error: h.error, success: h.success } }));
vi.mock('../../i18n', () => ({ t: (key: string) => key }));
vi.mock('../../store/root-store', () => ({
  useRootStore: Object.assign(
    (select: (s: unknown) => unknown) => select({ user: { name: 'u1', roles: [] } }),
    { getState: () => ({ user: { name: 'u1', roles: [] } }) },
  ),
}));
vi.mock('../../lib/menu-api', () => ({
  getRestaurantMenu: vi.fn(async () => []),
  getAggregatorMenu: vi.fn(async () => []),
}));
vi.mock('../../lib/pos-profile-api', () => ({ getCombinedPosProfile: vi.fn(), getCurrencyInfo: vi.fn() }));
vi.mock('../../lib/menu-course-api', () => ({ getMenuCourses: vi.fn(async () => []) }));
vi.mock('../../lib/customer-api', () => ({
  getCustomerGroups: vi.fn(async () => []),
  getCustomerTerritories: vi.fn(async () => []),
}));
vi.mock('../../lib/payment-api', () => ({ getPaymentModes: vi.fn(async () => []) }));
vi.mock('../../lib/order-api', async () => ({
  syncOrder: h.syncOrder,
  getTableOrder: vi.fn(async () => ({ message: null })),
  fetchInvoiceByName: vi.fn(),
  orderCommentForSync: (comment: string, isUpdate: boolean) => (isUpdate ? comment : comment || undefined),
}));

import { usePOSStore, type OrderItem } from '../../store/pos-store';
import type { POSInvoice } from '../../lib/order-api';
import { isReprintRequired, markBillPrinted } from './useBill';
import { useSendOrder } from './useSendOrder';

const store = () => usePOSStore.getState();

const saved = (overrides: Partial<POSInvoice> = {}) =>
  ({
    name: 'INV-1',
    order_type: 'Take Away',
    customer: 'C1',
    customer_name: 'Cust',
    mobile_number: '1',
    no_of_pax: 1,
    custom_comments: 'ring the bell',
    modified: '2026-01-01 10:00:00',
    invoice_printed: 0,
    docstatus: 0,
    grand_total: 20,
    rounded_total: 20,
    items: [{ name: 'r1', item_code: 'LATTE', item_name: 'Latte', qty: 2, rate: 10, comment: '', reservation_line_key: 'K1' }],
    ...overrides,
  }) as unknown as POSInvoice;

const send = async (opts?: { keepOpen?: boolean }) => {
  const { result } = renderHook(() => useSendOrder());
  let outcome;
  await act(async () => { outcome = await result.current.send(opts); });
  return outcome;
};

const sent = (call = 0) => h.syncOrder.mock.calls[call][0];

beforeEach(() => {
  h.syncOrder.mockReset();
  h.error.mockReset();
  h.success.mockReset();
  markBillPrinted('INV-1');
  usePOSStore.setState({
    posProfile: { name: 'P', branch: 'B' } as never,
    selectedOrderType: 'Take Away',
    selectedTable: null,
    selectedRoom: null,
    selectedAggregator: null,
    selectedCustomer: { id: 'C1', name: 'Cust', phone: '1' },
    isUpdatingOrder: false,
    orderId: null,
    originalOrderType: null,
    activeOrders: [{ id: 'LATTE', name: 'Latte', price: 10, quantity: 1, uniqueId: 'K1' } as OrderItem],
    savedInvoice: null,
    orderComment: '',
    noOfPax: 1,
    lastModifiedTime: null,
  });
});

describe('useSendOrder', () => {
  it('sends once on a double tap, even from two callers', async () => {
    let answer!: (v: unknown) => void;
    h.syncOrder.mockReturnValue(new Promise(resolve => { answer = resolve; }));
    const first = renderHook(() => useSendOrder());
    const second = renderHook(() => useSendOrder());

    let a!: Promise<unknown>;
    let b!: Promise<unknown>;
    act(() => {
      a = first.result.current.send();
      b = second.result.current.send();
    });
    expect(second.result.current.isSending).toBe(true);
    await act(async () => {
      answer({ message: saved() });
      await Promise.all([a, b]);
    });

    expect(h.syncOrder).toHaveBeenCalledTimes(1);
    await expect(b).resolves.toEqual({ ok: false });
    expect(second.result.current.isSending).toBe(false);
    expect(store().activeOrders).toHaveLength(0);
  });

  it('keepOpen then resend carries the same line keys, invoice and last_modified_time', async () => {
    h.syncOrder.mockResolvedValue({ message: saved() });
    await expect(send({ keepOpen: true })).resolves.toMatchObject({ ok: true, invoice: { name: 'INV-1' } });
    expect(store().orderId).toBe('INV-1');

    await send({ keepOpen: true });

    expect(sent(1)).toMatchObject({
      invoice: 'INV-1',
      last_invoice: 'INV-1',
      last_modified_time: '2026-01-01 10:00:00',
      items: [{ reservation_line_key: 'K1' }],
    });
    expect(sent(1).request_id).not.toBe(sent(0).request_id);
  });

  it('keeps the cart on a Failure status', async () => {
    h.syncOrder.mockResolvedValue({ message: { status: 'Failure' } });
    await expect(send()).resolves.toEqual({ ok: false });
    expect(store().activeOrders).toHaveLength(1);
    expect(h.error).toHaveBeenCalledWith('errors.order_sync_failed');
  });

  it('keeps the request id when no answer came back', async () => {
    h.syncOrder.mockRejectedValueOnce({ httpStatus: 0 }).mockResolvedValue({ message: saved() });
    await send();
    await send();
    expect(sent(1).request_id).toBe(sent(0).request_id);
  });

  it("sends '' when a saved comment is cleared", async () => {
    store().loadSavedInvoice(saved());
    store().setOrderComment('');
    h.syncOrder.mockResolvedValue({ message: saved({ custom_comments: '' }) });
    await send();
    expect(sent().comments).toBe('');
  });

  it('refuses to send a merged bill', async () => {
    store().loadSavedInvoice(saved({ custom_merged_pos_invoice: 'INV-2' }));
    await expect(send()).resolves.toEqual({ ok: false });
    expect(h.syncOrder).not.toHaveBeenCalled();
    expect(h.error).toHaveBeenCalledWith('errors.merged_bill_locked');
  });

  it('requires a reprint only when the lines of a printed bill change', async () => {
    h.syncOrder.mockResolvedValue({ message: saved({ invoice_printed: 1 }) });
    store().loadSavedInvoice(saved({ invoice_printed: 1 }));
    store().setOrderComment('other note');
    await send({ keepOpen: true });
    expect(isReprintRequired('INV-1')).toBe(false);

    await store().updateQuantity(store().activeOrders[0].uniqueId!, 3);
    await send();
    expect(isReprintRequired('INV-1')).toBe(true);
  });

  it('refuses an empty cart and a table order that is still loading', async () => {
    usePOSStore.setState({ orderLoading: true });
    await expect(send()).resolves.toEqual({ ok: false });
    usePOSStore.setState({ orderLoading: false, activeOrders: [] });
    await expect(send()).resolves.toEqual({ ok: false });
    expect(h.syncOrder).not.toHaveBeenCalled();
    expect(h.error.mock.calls).toEqual([['errors.order_loading'], ['errors.empty_order']]);
  });

  it('blocks cart edits until the send is answered', async () => {
    let answer!: (v: unknown) => void;
    h.syncOrder.mockReturnValue(new Promise(resolve => { answer = resolve; }));
    const hook = renderHook(() => useSendOrder());
    let pending!: Promise<unknown>;
    act(() => { pending = hook.result.current.send({ keepOpen: true }); });
    expect(store().isSending).toBe(true);
    await store().updateQuantity('K1', 5);
    expect(store().activeOrders[0].quantity).toBe(1);
    await act(async () => { answer({ message: saved() }); await pending; });
    expect(store().isSending).toBe(false);
  });
});
