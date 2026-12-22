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

const store = () => usePOSStore.getState();

describe('pos-store menu search reset', () => {
  beforeEach(() => {
    usePOSStore.setState({
      posProfile: { name: 'P' } as never,
      selectedOrderType: 'Take Away',
      selectedTable: null,
      selectedRoom: null,
      isUpdatingOrder: false,
      orderId: null,
      originalOrderType: null,
      activeOrders: [],
      searchQuery: 'mut',
    });
  });

  it('clears the search after an order is placed (resetOrderState)', () => {
    store().resetOrderState();
    expect(store().searchQuery).toBe('');
  });

  it('clears the search when the table order is cleared', () => {
    store().clearTableOrder();
    expect(store().searchQuery).toBe('');
  });

  it('clears the search when moving to another table', () => {
    usePOSStore.setState({ selectedTable: 'T1' });
    store().setSelectedTable('T2', null);
    expect(store().searchQuery).toBe('');
  });

  it('keeps the search when the same table is selected again', () => {
    usePOSStore.setState({ selectedTable: 'T1' });
    store().setSelectedTable('T1', null);
    expect(store().searchQuery).toBe('mut');
  });

  it('clears the search when the order type changes on a new order', () => {
    store().setSelectedOrderType('Delivery');
    expect(store().searchQuery).toBe('');
  });

  it('keeps the search when an invoice being edited changes order type', () => {
    usePOSStore.setState({ isUpdatingOrder: true, orderId: 'INV-1', originalOrderType: 'Take Away' });
    store().changeOrderTypeOnUpdate('Delivery');
    expect(store().searchQuery).toBe('mut');
  });

  it('keeps typed text while searching', () => {
    store().setSearchQuery('mutton');
    expect(store().searchQuery).toBe('mutton');
  });
});
