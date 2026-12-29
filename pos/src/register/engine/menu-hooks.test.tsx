import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, renderHook, screen } from '@testing-library/react';

vi.mock('@ury/core', () => ({
  call: { get: vi.fn(), post: vi.fn() },
  storage: { setItem: vi.fn(), getItem: vi.fn() },
  siteCurrencyCode: () => null,
  currencyDisplaySymbol: () => '',
}));
vi.mock('@ury/ui', () => ({ showToast: { error: vi.fn(), success: vi.fn() } }));
vi.mock('../../lib/menu-api', () => ({
  getRestaurantMenu: vi.fn(async () => []),
  getAggregatorMenu: vi.fn(async () => []),
}));
vi.mock('../../lib/pos-profile-api', () => ({ getCombinedPosProfile: vi.fn(), getCurrencyInfo: vi.fn() }));
vi.mock('../../lib/menu-course-api', () => ({ getMenuCourses: vi.fn(async () => []) }));
vi.mock('../../lib/customer-api', () => ({ getCustomerGroups: vi.fn(), getCustomerTerritories: vi.fn() }));
vi.mock('../../lib/payment-api', () => ({ getPaymentModes: vi.fn(async () => []) }));
vi.mock('../../lib/order-api', () => ({ getTableOrder: vi.fn() }));
vi.mock('../../lib/register-api', () => ({ previewOrderTotals: vi.fn() }));
vi.mock('../../lib/availability-api', () => ({
  getItemAvailability: vi.fn(async ({ item_code }: { item_code: string }) => ({
    item_code, sellable: item_code !== 'TEA', available_qty: item_code === 'CAKE' ? 1 : null, reason_code: 'PLAN_EXHAUSTED',
  })),
  getAvailabilityMessage: () => 'Sold out',
}));
vi.mock('../../i18n', () => ({ t: (key: string) => key }));

import { usePOSStore, type MenuItem } from '../../store/pos-store';
import { getRestaurantMenu } from '../../lib/menu-api';
import { previewOrderTotals } from '../../lib/register-api';
import { findItemByCode, MENU_REFETCH_MS, orderCourses, useMenu } from './useMenu';
import { LONG_PRESS_MS, useItemTap, type ItemTapMenu } from './useItemTap';
import { PREVIEW_DEBOUNCE_MS, useTotalsPreview } from './useTotalsPreview';

const store = () => usePOSStore.getState();
const item = (code: string, course = 'Drinks') =>
  ({ id: code, item: code, name: code, item_name: code, price: 10, course }) as MenuItem;
const row = (code: string) => ({ item: code, item_name: code, item_image: null, rate: 10, course: 'Drinks' });
const tick = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });

beforeEach(() => {
  vi.useFakeTimers();
  vi.clearAllMocks();
  usePOSStore.setState({
    posProfile: { name: 'P', branch: 'B', company: 'C' } as never,
    selectedOrderType: 'Take Away',
    selectedTable: null,
    selectedRoom: null,
    selectedAggregator: null,
    selectedCustomer: null,
    activeOrders: [],
    savedInvoice: null,
    menuItems: [],
    categories: [],
    selectedCategory: '',
    searchQuery: '',
    quickFilter: 'all',
    selectedItem: null,
    menuLoading: false,
    orderLoading: false,
    profileLoading: false,
    isUpdatingOrder: false,
    error: null,
  });
});
afterEach(() => vi.useRealTimers());

describe('menu helpers', () => {
  it('finds by exact code, then by a unique prefix only', () => {
    const items = [{ item: 'A1' }, { item: 'A10' }, { item: 'B22' }];
    expect(findItemByCode(items, 'a1')?.item).toBe('A1');
    expect(findItemByCode(items, 'b')?.item).toBe('B22');
    expect(findItemByCode(items, 'a')).toBeNull();
    expect(findItemByCode(items, ' ')).toBeNull();
  });

  it('puts the layout courses first', () => {
    const courses = [{ name: 'A' }, { name: 'B' }, { name: 'C' }];
    expect(orderCourses(courses, ['C', 'B']).map((c) => c.name)).toEqual(['C', 'B', 'A']);
  });
});

describe('useMenu', () => {
  it('orders courses, marks sold out and refetches every five minutes', async () => {
    vi.mocked(getRestaurantMenu).mockResolvedValue([row('TEA'), row('CAKE')] as never);
    usePOSStore.setState({
      categories: [{ name: 'Food', label: 'Food' }, { name: 'Drinks', label: 'Drinks' }],
      posProfile: {
        name: 'P', branch: 'B', company: 'C',
        custom_pos_tile_layout: JSON.stringify({ version: 1, tiles: [], courseOrder: ['Drinks'] }),
      } as never,
    });
    const { result } = renderHook(() => useMenu());
    await tick(0);

    expect(result.current.courses.map((c) => [c.name, c.count])).toEqual([['Drinks', 2], ['Food', 0]]);
    // Sold-out items sort last.
    expect(result.current.items.map((i) => i.item)).toEqual(['CAKE', 'TEA']);
    expect(result.current.isUnavailable({ item: 'TEA' })).toBe(true);
    expect(result.current.headroom({ item: 'CAKE' })).toBe(1);

    expect(getRestaurantMenu).toHaveBeenCalledTimes(1);
    await tick(MENU_REFETCH_MS);
    expect(getRestaurantMenu).toHaveBeenCalledTimes(2);
  });

  it('keeps the menu when a background refetch fails', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    vi.mocked(getRestaurantMenu).mockResolvedValueOnce([row('CAKE')] as never);
    const { result } = renderHook(() => useMenu());
    await tick(0);
    vi.mocked(getRestaurantMenu).mockRejectedValueOnce(new Error('offline'));
    await tick(MENU_REFETCH_MS);
    expect(result.current.error).toBeNull();
    expect(result.current.allItems).toHaveLength(1);
  });
});

describe('useItemTap', () => {
  const menu: ItemTapMenu = {
    isUnavailable: (i) => i.item === 'TEA',
    unavailableReason: () => 'Sold out',
    headroom: (i) => (i.item === 'CAKE' ? 1 - store().activeOrders.length : undefined),
  };
  let dialogOpen = false;
  function Button({ code }: { code: string }) {
    const tap = useItemTap(menu);
    dialogOpen = tap.isDialogOpen;
    return <button {...tap.bind(item(code))}>{code}</button>;
  }
  const press = (el: HTMLElement) => fireEvent.pointerDown(el, { button: 0 });

  beforeEach(() => { dialogOpen = false; });

  it('adds one per tap, at once', () => {
    render(<Button code="COFFEE" />);
    const button = screen.getByText('COFFEE');
    press(button);
    fireEvent.click(button);
    press(button);
    fireEvent.click(button);
    expect(store().activeOrders.map((l) => l.quantity)).toEqual([2]);
    expect(dialogOpen).toBe(false);
  });

  it('opens the options on press and hold without adding', async () => {
    render(<Button code="COFFEE" />);
    const button = screen.getByText('COFFEE');
    press(button);
    await tick(LONG_PRESS_MS);
    fireEvent.contextMenu(button);
    fireEvent.click(button);
    expect(dialogOpen).toBe(true);
    expect(store().selectedItem?.id).toBe('COFFEE');
    expect(store().activeOrders).toEqual([]);
  });

  it('opens the options on right click and Shift+Enter', () => {
    render(<Button code="COFFEE" />);
    fireEvent.contextMenu(screen.getByText('COFFEE'));
    expect(dialogOpen).toBe(true);
    usePOSStore.setState({ selectedItem: null });
    fireEvent.keyDown(screen.getByText('COFFEE'), { key: 'Enter', shiftKey: true });
    expect(store().selectedItem?.id).toBe('COFFEE');
    expect(store().activeOrders).toEqual([]);
  });

  it('refuses sold-out items, capacity overflow and merged bills', () => {
    render(<><Button code="TEA" /><Button code="CAKE" /></>);
    fireEvent.click(screen.getByText('TEA'));
    expect(store().activeOrders).toEqual([]);
    fireEvent.click(screen.getByText('CAKE'));
    fireEvent.click(screen.getByText('CAKE'));
    expect(store().activeOrders.map((l) => l.quantity)).toEqual([1]);

    usePOSStore.setState({ activeOrders: [], savedInvoice: { mergedInvoice: 'INV-2' } as never });
    fireEvent.click(screen.getByText('CAKE'));
    expect(store().activeOrders).toEqual([]);
  });
});

describe('useTotalsPreview', () => {
  const totals = (grand: number) => ({
    net_total: 10, taxes: [], total_taxes: grand - 10, grand_total: grand, rounded_total: grand,
  });
  const setQty = (quantity: number) =>
    act(() => usePOSStore.setState({ activeOrders: [{ ...item('COFFEE'), uniqueId: 'u', quantity }] }));

  it('debounces, estimates until answered and ignores a stale answer', async () => {
    let answerFirst: (value: ReturnType<typeof totals>) => void = () => {};
    vi.mocked(previewOrderTotals)
      .mockImplementationOnce(() => new Promise((resolve) => { answerFirst = resolve; }))
      .mockResolvedValue(totals(24));
    const { result } = renderHook(() => useTotalsPreview());
    setQty(1);
    expect(result.current).toMatchObject({ total: 10, isEstimate: true, isLoading: true });
    await tick(PREVIEW_DEBOUNCE_MS - 1);
    expect(previewOrderTotals).not.toHaveBeenCalled();
    await tick(1);
    setQty(2);
    await tick(PREVIEW_DEBOUNCE_MS);
    await act(async () => answerFirst(totals(12)));
    expect(result.current).toMatchObject({ total: 24, isEstimate: false });
  });

  it('falls back to the estimate when the call fails', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    vi.mocked(previewOrderTotals).mockRejectedValue(new Error('offline'));
    const { result } = renderHook(() => useTotalsPreview());
    setQty(3);
    await tick(PREVIEW_DEBOUNCE_MS);
    expect(result.current).toMatchObject({ total: 30, isEstimate: true, isLoading: false });
  });
});
