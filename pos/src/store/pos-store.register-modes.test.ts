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
vi.mock('../lib/order-api', () => ({ getTableOrder: vi.fn(async () => ({ message: null })) }));

import { isCartDirty, isCartLocked, usePOSStore, type OrderItem } from './pos-store';
import { getAggregatorMenu, getRestaurantMenu } from '../lib/menu-api';
import { getTableOrder, type POSInvoice } from '../lib/order-api';

const store = () => usePOSStore.getState();

const menuRow = (item: string, rate: number) => ({
  item, item_name: item, item_image: null, rate, course: 'Drinks',
});

const line = (id: string, extra: Partial<OrderItem> = {}) =>
  ({ id, name: id, item: id, price: 10, quantity: 1, ...extra }) as OrderItem;

const doc = (overrides: Partial<POSInvoice> = {}) =>
  ({
    name: 'INV-1',
    order_type: 'Dine In',
    restaurant_table: 'T1',
    custom_restaurant_room: 'Hall',
    customer: 'C1',
    customer_name: 'Cust',
    mobile_number: '1',
    no_of_pax: 3,
    custom_comments: 'window seat',
    modified: '2026-01-01 10:00:00',
    invoice_printed: 1,
    docstatus: 0,
    grand_total: 21,
    rounded_total: 21,
    net_total: 20,
    items: [{ name: 'r1', item_code: 'LATTE', item_name: 'Latte', qty: 2, rate: 10, comment: 'hot', reservation_line_key: 'K1' }],
    ...overrides,
  }) as unknown as POSInvoice;

describe('pos-store register modes', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    usePOSStore.setState({
      posProfile: { name: 'P', branch: 'B', edit_order_type: 1 } as never,
      selectedOrderType: 'Take Away',
      selectedTable: null,
      selectedRoom: null,
      selectedAggregator: null,
      selectedCustomer: null,
      customerSource: 'auto',
      isUpdatingOrder: false,
      orderId: null,
      originalOrderType: null,
      activeOrders: [],
      savedInvoice: null,
      carryCartToTable: false,
      orderComment: '',
      noOfPax: 1,
      menuItems: [],
      error: null,
    });
  });

  it('keeps the same item with another note on its own line', async () => {
    await store().addToOrder(line('LATTE'));
    await store().addToOrder(line('LATTE', { comment: 'hot' }));
    await store().addToOrder(line('LATTE'));
    await store().addToOrder(line('LATTE', { comment: 'hot' }));

    const [plain, noted] = store().activeOrders;
    expect(store().activeOrders).toHaveLength(2);
    expect(plain.quantity).toBe(2);
    expect(noted).toMatchObject({ comment: 'hot', quantity: 2 });
    expect(noted.uniqueId).not.toBe(plain.uniqueId);
    expect(noted.reservationLineKey).not.toBe(plain.reservationLineKey);
    expect(store().getItemQuantityFromCart(line('LATTE'))).toBe(4);
  });

  it('adds a tap to the line without a note and keeps the saved key of a noted line', async () => {
    store().loadSavedInvoice(doc());
    await store().addToOrder(line('LATTE'));

    expect(store().activeOrders).toHaveLength(2);
    expect(store().activeOrders[0]).toMatchObject({ reservationLineKey: 'K1', quantity: 2, comment: 'hot' });
    expect(store().activeOrders[1].quantity).toBe(1);
  });

  it('loads a saved invoice and is dirty only after a change', () => {
    store().loadSavedInvoice(doc());

    expect(store()).toMatchObject({
      selectedOrderType: 'Dine In',
      originalOrderType: 'Dine In',
      selectedTable: 'T1',
      selectedRoom: 'Hall',
      orderId: 'INV-1',
      isUpdatingOrder: true,
      noOfPax: 3,
      orderComment: 'window seat',
      lastModifiedTime: '2026-01-01 10:00:00',
    });
    expect(store().savedInvoice).toMatchObject({ printed: true, grandTotal: 21, netTotal: 20, mergedInvoice: null });
    expect(isCartDirty(store())).toBe(false);
    expect(isCartLocked(store())).toBe(false);

    store().setOrderComment('');
    expect(isCartDirty(store())).toBe(true);
    store().resetOrderState();
    expect(store().savedInvoice).toBeNull();
  });

  it('flags a merged bill as locked', () => {
    store().loadSavedInvoice(doc({ custom_merged_pos_invoice: 'INV-2' }));
    expect(isCartLocked(store())).toBe(true);
  });

  it('keeps the selected table when it is a merged partner of the invoice table', async () => {
    vi.mocked(getTableOrder).mockResolvedValueOnce({ message: doc() });
    usePOSStore.setState({ selectedTable: 'T2', selectedRoom: 'Hall', selectedOrderType: 'Dine In' });

    await store().loadTableOrder('T2');

    expect(store().selectedTable).toBe('T2');
    expect(store().savedInvoice?.name).toBe('INV-1');
  });

  it('re-prices the cart on a new order type', async () => {
    vi.mocked(getRestaurantMenu).mockResolvedValueOnce([menuRow('LATTE', 15)]);
    await store().addToOrder(line('LATTE', { comment: 'hot' }));

    const result = await store().switchOrderTypeKeepingCart('Delivery');

    expect(result).toMatchObject({ applied: true, removed: [] });
    expect(store().selectedOrderType).toBe('Delivery');
    expect(store().activeOrders[0]).toMatchObject({ price: 15, comment: 'hot' });
  });

  it('changes nothing until the removal of missing lines is confirmed', async () => {
    vi.mocked(getRestaurantMenu).mockResolvedValueOnce([menuRow('LATTE', 15)]);
    usePOSStore.setState({ selectedOrderType: 'Dine In', selectedTable: 'T1', selectedRoom: 'Hall' });
    await store().addToOrder(line('LATTE'));
    await store().addToOrder(line('SOUP'));

    const result = await store().switchOrderTypeKeepingCart('Take Away');

    expect(result.removed.map(item => item.id)).toEqual(['SOUP']);
    expect(store().selectedOrderType).toBe('Dine In');
    expect(store().activeOrders).toHaveLength(2);
    expect(getRestaurantMenu).toHaveBeenCalledWith('P', null, 'Take Away');

    expect(result.confirm()).toBe(true);
    expect(store()).toMatchObject({ selectedOrderType: 'Take Away', selectedTable: null, selectedRoom: null });
    expect(store().activeOrders.map(item => item.id)).toEqual(['LATTE']);
  });

  it('keeps the cart when the new menu cannot be loaded', async () => {
    vi.mocked(getRestaurantMenu).mockRejectedValueOnce(new Error('offline'));
    vi.spyOn(console, 'error').mockImplementation(() => {});
    await store().addToOrder(line('LATTE'));

    const result = await store().switchOrderTypeKeepingCart('Delivery');

    expect(result.blocked).toBe('menu_failed');
    expect(store().selectedOrderType).toBe('Take Away');
    expect(store().activeOrders).toHaveLength(1);
  });

  it('refuses a saved bill when order type edit is off', async () => {
    usePOSStore.setState({ posProfile: { name: 'P', branch: 'B' } as never });
    store().loadSavedInvoice(doc());

    const result = await store().switchOrderTypeKeepingCart('Delivery');

    expect(result.blocked).toBe('locked');
    expect(store().selectedOrderType).toBe('Dine In');
  });

  it('keeps a saved bill in update mode', async () => {
    vi.mocked(getRestaurantMenu).mockResolvedValue([menuRow('LATTE', 15)]);
    store().loadSavedInvoice(doc());

    await store().switchOrderTypeKeepingCart('Take Away');

    expect(store()).toMatchObject({ selectedOrderType: 'Take Away', orderId: 'INV-1', isUpdatingOrder: true });
    expect(store().activeOrders[0].reservationLineKey).toBe('K1');
    expect(isCartDirty(store())).toBe(true);
  });

  it('prices from the aggregator menu', async () => {
    vi.mocked(getAggregatorMenu).mockResolvedValueOnce([menuRow('LATTE', 18)]);
    await store().addToOrder(line('LATTE'));

    await store().switchOrderTypeKeepingCart('Aggregators', { aggregator: 'Talabat' });

    expect(store().selectedAggregator).toEqual({ customer: 'Talabat' });
    expect(store().activeOrders[0].price).toBe(18);
  });

  it('keeps the cart when a table is picked after switching to Dine In', async () => {
    vi.mocked(getRestaurantMenu).mockResolvedValue([menuRow('LATTE', 15)]);
    await store().addToOrder(line('LATTE'));
    await store().switchOrderTypeKeepingCart('Dine In');

    await store().loadTableOrder('T1');

    expect(store().activeOrders.map(item => item.id)).toEqual(['LATTE']);
  });

  it('adds carried lines to the order already on the picked table', async () => {
    vi.mocked(getRestaurantMenu).mockResolvedValue([menuRow('LATTE', 15)]);
    vi.mocked(getTableOrder).mockResolvedValueOnce({ message: doc() });
    await store().addToOrder(line('LATTE'));
    await store().switchOrderTypeKeepingCart('Dine In');

    await store().loadTableOrder('T1');

    expect(store().activeOrders).toHaveLength(2);
    expect(isCartDirty(store())).toBe(true);
  });

  it('refuses cart edits on a merged bill and during a send', async () => {
    store().loadSavedInvoice(doc({ custom_merged_pos_invoice: 'INV-2' }));
    const before = store().activeOrders;
    const id = before[0].uniqueId!;
    await store().addToOrder(line('SOUP'));
    await store().updateQuantity(id, 5);
    await store().removeFromOrder(id);
    expect(store().activeOrders).toEqual(before);

    usePOSStore.setState({ savedInvoice: null, isSending: true });
    await store().addToOrder(line('SOUP'));
    expect(store().activeOrders).toEqual(before);
    usePOSStore.setState({ isSending: false });
  });

  it('keeps a saved line that is no longer on the menu', async () => {
    store().loadSavedInvoice(doc());
    vi.mocked(getRestaurantMenu).mockResolvedValueOnce([] as never);
    const result = await store().switchOrderTypeKeepingCart('Delivery');
    expect(result).toMatchObject({ applied: true, removed: [] });
    expect(store().activeOrders.map(l => l.id)).toEqual(['LATTE']);
  });

  it('prices aggregator orders from the aggregator menu only', async () => {
    usePOSStore.setState({ selectedOrderType: 'Aggregators', selectedAggregator: { customer: 'Talabat' } });
    await store().fetchMenuItems();
    expect(getAggregatorMenu).toHaveBeenCalledWith('Talabat');
    expect(getRestaurantMenu).not.toHaveBeenCalled();

    // The aggregator is still selected after another type showed the restaurant menu.
    vi.mocked(getAggregatorMenu).mockClear();
    usePOSStore.setState({ selectedOrderType: 'Take Away' });
    store().loadSavedInvoice(doc({ order_type: 'Aggregators', customer: 'Talabat', restaurant_table: undefined }));
    expect(getAggregatorMenu).toHaveBeenCalledWith('Talabat');
  });

  it('drops the table when its order cannot be loaded for carried lines', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    vi.mocked(getTableOrder).mockRejectedValueOnce(new Error('offline'));
    usePOSStore.setState({
      selectedOrderType: 'Dine In', activeOrders: [line('LATTE')], carryCartToTable: true,
      selectedTable: 'T1', selectedRoom: 'Hall',
    });
    await store().loadTableOrder('T1');
    expect(store()).toMatchObject({ selectedTable: null, selectedRoom: null, orderLoading: false });
    expect(store().activeOrders).toHaveLength(1);
  });
});
