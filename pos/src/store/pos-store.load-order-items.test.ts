import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('@ury/core', () => ({
  call: { get: vi.fn(), post: vi.fn() },
  storage: { setItem: vi.fn(), getItem: vi.fn() },
  siteCurrencyCode: () => null,
  currencyDisplaySymbol: () => '',
}));
vi.mock('../lib/menu-api', () => ({
  getRestaurantMenu: vi.fn(async () => []),
  getAggregatorMenu: vi.fn(async () => []),
}));
vi.mock('../lib/pos-profile-api', () => ({
  getCombinedPosProfile: vi.fn(),
  getCurrencyInfo: vi.fn(),
}));
vi.mock('../lib/menu-course-api', () => ({ getMenuCourses: vi.fn(async () => []) }));
vi.mock('../lib/customer-api', () => ({
  getCustomerGroups: vi.fn(async () => []),
  getCustomerTerritories: vi.fn(async () => []),
}));
vi.mock('../lib/payment-api', () => ({ getPaymentModes: vi.fn(async () => []) }));
vi.mock('../lib/order-api', () => ({
  getTableOrder: vi.fn(async () => ({ message: null })),
}));

import { usePOSStore } from './pos-store';
import type { POSInvoiceItem } from '../lib/order-api';

const store = () => usePOSStore.getState();

const invoiceRow = (overrides: Partial<POSInvoiceItem>): POSInvoiceItem => ({
  name: 'row-1',
  item_code: 'LATTE',
  item_name: 'Latte',
  description: '',
  item_group: 'Beverages',
  image: '',
  qty: 1,
  comment: '',
  reservation_line_key: null,
  rate: 15,
  amount: 15,
  discount_percentage: 0,
  discount_amount: 0,
  ...overrides,
});

describe('pos-store loadOrderItems', () => {
  beforeEach(() => {
    usePOSStore.setState({
      posProfile: { name: 'P' } as never,
      selectedOrderType: 'Dine In',
      selectedTable: null,
      selectedRoom: null,
      isUpdatingOrder: false,
      orderId: null,
      originalOrderType: null,
      activeOrders: [],
      error: null,
    });
  });

  it('keeps reservation_line_key, comment, quantity and price of a saved row', () => {
    store().loadOrderItems([
      invoiceRow({
        reservation_line_key: 'LATTE|||15||0',
        comment: 'hot',
        qty: 2,
        rate: 15,
        amount: 30,
      }),
    ]);

    const [line] = store().activeOrders;
    expect(store().activeOrders).toHaveLength(1);
    expect(line.reservationLineKey).toBe('LATTE|||15||0');
    expect(line.comment).toBe('hot');
    expect(line.quantity).toBe(2);
    expect(line.price).toBe(15);
  });

  it('keeps two rows of the same item as two lines and updates only the targeted one', async () => {
    store().loadOrderItems([
      invoiceRow({ name: 'row-a', reservation_line_key: 'A', qty: 1 }),
      invoiceRow({ name: 'row-b', reservation_line_key: 'B', qty: 1 }),
    ]);

    const [first, second] = store().activeOrders;
    expect(store().activeOrders).toHaveLength(2);
    expect(first.uniqueId).not.toBe(second.uniqueId);
    expect(first.reservationLineKey).toBe('A');
    expect(second.reservationLineKey).toBe('B');

    await store().updateQuantity(second.uniqueId as string, 3);

    const after = store().activeOrders;
    expect(after[0].quantity).toBe(1);
    expect(after[1].quantity).toBe(3);
    expect(after[0].reservationLineKey).toBe('A');
    expect(after[1].reservationLineKey).toBe('B');
  });

  it('gives two rows of the same item without keys different uniqueIds', () => {
    store().loadOrderItems([
      invoiceRow({ name: 'row-a' }),
      invoiceRow({ name: 'row-b' }),
    ]);

    const [first, second] = store().activeOrders;
    expect(store().activeOrders).toHaveLength(2);
    expect(first.uniqueId).toBeDefined();
    expect(second.uniqueId).toBeDefined();
    expect(first.uniqueId).not.toBe(second.uniqueId);
  });

  it('adding a different item after loading keeps the loaded line key and adds a new line', async () => {
    store().loadOrderItems([
      invoiceRow({ reservation_line_key: 'LATTE|||15||0', comment: 'hot', qty: 2 }),
    ]);
    const loadedLatte = store().activeOrders[0];

    await store().addToOrder({
      id: 'TEA',
      name: 'Tea',
      price: 10,
      quantity: 1,
      item: 'TEA',
      item_name: 'Tea',
      item_image: null,
      course: '',
      description: '',
      special_dish: 0,
      tax_rate: 0,
    } as never);

    const orders = store().activeOrders;
    expect(orders).toHaveLength(2);
    const latte = orders.find(o => o.id === 'LATTE');
    const tea = orders.find(o => o.id === 'TEA');
    expect(latte?.reservationLineKey).toBe(loadedLatte.reservationLineKey);
    expect(latte?.reservationLineKey).toBe('LATTE|||15||0');
    expect(tea).toBeDefined();
    expect(tea?.quantity).toBe(1);
  });

  it('adding the same item after loading raises that line quantity and keeps its key', async () => {
    store().loadOrderItems([
      invoiceRow({ reservation_line_key: 'LATTE|||15||0', qty: 2 }),
    ]);

    await store().addToOrder({
      id: 'LATTE',
      name: 'Latte',
      price: 15,
      quantity: 1,
      item: 'LATTE',
      item_name: 'Latte',
      item_image: null,
      course: '',
      description: '',
      special_dish: 0,
      tax_rate: 0,
    } as never);

    const orders = store().activeOrders;
    expect(orders).toHaveLength(1);
    expect(orders[0].quantity).toBe(3);
    expect(orders[0].reservationLineKey).toBe('LATTE|||15||0');
  });
});

describe('pos-store setOrderForUpdate', () => {
  it('keeps the time the order was last seen, also after its table is selected', () => {
    usePOSStore.getState().setOrderForUpdate('INV-1', '2026-12-28 10:00:00.000001');
    usePOSStore.getState().setSelectedTable('T5', null, true);

    expect(usePOSStore.getState().lastModifiedTime).toBe('2026-12-28 10:00:00.000001');
  });

  it('drops the time of the previous order', () => {
    usePOSStore.getState().setOrderForUpdate('INV-1', '2026-12-28 10:00:00.000001');
    usePOSStore.getState().setOrderForUpdate(null);

    expect(usePOSStore.getState().lastModifiedTime).toBeNull();
  });
});
