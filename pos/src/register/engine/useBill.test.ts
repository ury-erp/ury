import { act, renderHook } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const h = vi.hoisted(() => ({ fetch: vi.fn(), roles: [] as string[] }));

vi.mock('@ury/core', () => ({
  call: { get: vi.fn(), post: vi.fn() },
  db: {},
  storage: { setItem: vi.fn(), getItem: vi.fn() },
  siteCurrencyCode: () => null,
  currencyDisplaySymbol: () => '',
}));
vi.mock('../../store/root-store', () => ({
  useRootStore: (select: (s: unknown) => unknown) => select({ user: { name: 'u1', roles: h.roles } }),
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
vi.mock('../../lib/order-api', () => ({
  getTableOrder: vi.fn(async () => ({ message: null })),
  fetchInvoiceByName: h.fetch,
}));

import { usePOSStore, type OrderItem } from '../../store/pos-store';
import type { POSInvoice } from '../../lib/order-api';
import { markBillPrinted, requireReprint, useBill } from './useBill';

const store = () => usePOSStore.getState();
const latte = { id: 'LATTE', name: 'Latte', price: 10, quantity: 1, uniqueId: 'K9' } as OrderItem;

const saved = (overrides: Partial<POSInvoice> = {}) =>
  ({
    name: 'INV-1',
    order_type: 'Take Away',
    customer: 'C1',
    customer_name: 'Cust',
    invoice_printed: 1,
    docstatus: 0,
    net_total: 20,
    total_taxes_and_charges: 1,
    grand_total: 21,
    rounded_total: 21,
    items: [{ name: 'r1', item_code: 'LATTE', item_name: 'Latte', qty: 2, rate: 10, comment: '', reservation_line_key: 'K1' }],
    ...overrides,
  }) as unknown as POSInvoice;

const bill = () => renderHook(() => useBill()).result;

beforeEach(() => {
  h.fetch.mockReset();
  h.roles = [];
  markBillPrinted('INV-1');
  usePOSStore.setState({
    posProfile: { name: 'P', branch: 'B' } as never,
    selectedOrderType: 'Take Away',
    selectedTable: null,
    selectedRoom: null,
    selectedCustomer: null,
    selectedAggregator: null,
    isUpdatingOrder: false,
    orderId: null,
    activeOrders: [],
    savedInvoice: null,
    orderComment: '',
    noOfPax: 1,
  });
});

describe('useBill', () => {
  it('uses server totals until the cart changes', async () => {
    store().loadSavedInvoice(saved());
    const result = bill();
    expect(result.current).toMatchObject({
      isSaved: true, isDirty: false, isEstimate: false, subtotal: 20, taxes: 1, total: 21,
      itemCount: 2, canPay: true, needsPrint: false,
    });

    await act(() => store().updateQuantity(store().activeOrders[0].uniqueId!, 3));
    expect(result.current).toMatchObject({
      isDirty: true, isEstimate: true, total: 30, canPay: false, payBlocked: 'dirty',
    });
  });

  it('detects dirty on a change of pax, comment or customer', () => {
    for (const change of [
      () => store().setNoOfPax(4),
      () => store().setOrderComment('x'),
      () => store().setSelectedCustomer({ id: 'C2', name: 'Other', phone: '' }),
    ]) {
      store().loadSavedInvoice(saved());
      expect(bill().current.isDirty).toBe(false);
      change();
      expect(bill().current.isDirty).toBe(true);
    }
  });

  it('asks for a print when unprinted or changed after printing', () => {
    store().loadSavedInvoice(saved({ invoice_printed: 0 }));
    expect(bill().current.needsPrint).toBe(true);
    store().loadSavedInvoice(saved());
    requireReprint('INV-1');
    expect(bill().current.needsPrint).toBe(true);
    markBillPrinted('INV-1');
    expect(bill().current.needsPrint).toBe(false);
  });

  it('asks for a print while the server says the bill changed after printing', () => {
    store().loadSavedInvoice(saved({ custom_bill_changed_after_print: 1 } as never));
    expect(bill().current.needsPrint).toBe(true);
    act(() => markBillPrinted('INV-1'));
    expect(bill().current.needsPrint).toBe(false);
  });

  it('blocks pay for a user without the billing role', () => {
    usePOSStore.setState({ posProfile: { role_allowed_for_billing: [{ role: 'URY Cashier' }] } as never });
    store().loadSavedInvoice(saved());
    expect(bill().current.payBlocked).toBe('role');
    h.roles = ['URY Cashier'];
    expect(bill().current.canPay).toBe(true);
  });

  it('refuses newBill and openBill on unsent changes unless discarded', async () => {
    usePOSStore.setState({ activeOrders: [latte] });
    h.fetch.mockResolvedValue(saved());
    const { current } = bill();

    expect(current.newBill()).toBe('dirty');
    await expect(current.openBill('INV-1')).resolves.toBe('dirty');
    expect(h.fetch).not.toHaveBeenCalled();
    expect(store().activeOrders).toHaveLength(1);

    await act(async () => { await current.openBill('INV-1', { discard: true }); });
    expect(store().orderId).toBe('INV-1');
  });

  it('does not overwrite lines added while the bill was loading', async () => {
    h.fetch.mockImplementation(async () => {
      usePOSStore.setState({ activeOrders: [latte] });
      return saved();
    });
    await expect(bill().current.openBill('INV-1')).resolves.toBe('dirty');
    expect(store().orderId).toBeNull();
  });
});
