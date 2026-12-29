import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const h = vi.hoisted(() => ({
  syncOrder: vi.fn(),
  fetchInvoice: vi.fn(),
  menu: vi.fn(),
  post: vi.fn(),
  print: vi.fn(),
  saveLayout: vi.fn(),
  user: { name: 'u1', roles: [] as string[] },
}));

vi.mock('@ury/core', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@ury/core')>()),
  call: { get: vi.fn(async () => ({ message: {} })), post: h.post },
}));
vi.mock('../../../i18n', () => ({ t: (key: string) => key }));
vi.mock('../../../store/root-store', () => ({
  useRootStore: Object.assign((select: (s: unknown) => unknown) => select({ user: h.user }), {
    getState: () => ({ user: h.user }),
  }),
}));
vi.mock('../../../lib/menu-api', () => ({ getRestaurantMenu: h.menu, getAggregatorMenu: h.menu }));
vi.mock('../../../lib/menu-course-api', () => ({ getMenuCourses: vi.fn(async () => []) }));
vi.mock('../../../lib/availability-api', async (importOriginal) => ({
  ...(await importOriginal<object>()),
  getItemAvailability: vi.fn(async () => null),
}));
vi.mock('../../../lib/order-api', async (importOriginal) => ({
  ...(await importOriginal<object>()),
  syncOrder: h.syncOrder,
  getTableOrder: vi.fn(async () => ({ message: null })),
  fetchInvoiceByName: h.fetchInvoice,
}));
vi.mock('../../../lib/register-api', () => ({
  previewOrderTotals: vi.fn(async () => ({ net_total: 5, taxes: [], total_taxes: 0, grand_total: 5, rounded_total: 5 })),
  previewBillDiscount: vi.fn(),
  saveTileLayout: h.saveLayout,
  getDeliveryRiders: vi.fn(async () => []),
  setDeliveryRider: vi.fn(),
  getLoyaltyInfo: vi.fn(async () => null),
}));
vi.mock('../../../lib/print', () => ({
  openPrintWindow: vi.fn(() => ({ close: vi.fn(), closed: false })),
  openCashDrawer: vi.fn(),
  printOrder: h.print,
  PrintBlockedError: class extends Error {},
}));
vi.mock('../../../lib/kot-status-api', () => ({ getOrderKotStatus: vi.fn(async () => ({ items: {} })) }));
vi.mock('../../../components/CustomerPicker', () => ({
  CustomerPicker: () => <input aria-label="customer-search" />,
}));
vi.mock('../../engine/components/RelatedBills', () => ({
  RelatedBills: () => <button type="button">related-bill</button>,
}));
vi.mock('../../../components/ProductDialog', () => ({ default: () => <div data-testid="product-dialog" /> }));

import { getItemAvailability } from '../../../lib/availability-api';
import type { POSInvoice } from '../../../lib/order-api';
import { usePOSStore } from '../../../store/pos-store';
import { useRegisterDialogs } from '../../engine/gaps/useRegisterActions';
import TilesMode from '.';
import { buildLayout, moveTile } from './layout';

const invoice = (over: Record<string, unknown> = {}) =>
  ({
    name: 'INV-1',
    order_type: 'Take Away',
    customer: 'C1',
    customer_name: 'Cust',
    status: 'Draft',
    docstatus: 0,
    invoice_printed: 0,
    net_total: 10,
    grand_total: 10,
    rounded_total: 10,
    items: [{ name: 'r1', item_code: 'tea', item_name: 'Tea', qty: 2, rate: 5, reservation_line_key: 'a' }],
    ...over,
  }) as unknown as POSInvoice;

const profile = (over: Record<string, unknown> = {}) =>
  ({ name: 'P', branch: 'B', company: 'Co', paymentModes: [], ...over }) as never;

const lines = () => usePOSStore.getState().activeOrders;

const withLayout = (tiles: unknown[]) =>
  usePOSStore.setState({
    posProfile: profile({ custom_pos_tile_layout: JSON.stringify({ version: 1, tiles, courseOrder: [] }) }),
  });

const tileNames = () => screen.getAllByTestId('tile').map((tile) => tile.textContent);

const renderMode = async () => {
  render(<TilesMode />);
  await screen.findByRole('button', { name: /^Tea/ });
};

const addTea = () => fireEvent.click(screen.getByRole('button', { name: /^Tea/ }));

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  h.user.roles = [];
  useRegisterDialogs.setState({ confirmNew: false, paying: null });
  h.menu.mockResolvedValue([
    { item: 'tea', item_name: 'Tea', rate: 5, course: 'Drinks' },
    { item: 'cake', item_name: 'Cake', rate: 8, course: 'Sweets' },
  ]);
  h.syncOrder.mockResolvedValue({ message: invoice() });
  h.fetchInvoice.mockResolvedValue(invoice());
  h.post.mockResolvedValue({ message: {} });
  h.print.mockResolvedValue('socket');
  usePOSStore.setState({
    posProfile: profile(),
    paymentModes: ['Cash', 'Card'],
    fetchPaymentModes: vi.fn(),
    activeOrders: [],
    savedInvoice: null,
    selectedOrderType: 'Take Away',
    selectedTable: null,
    selectedAggregator: null,
    selectedCategory: '',
    searchQuery: '',
    quickFilter: 'all',
    selectedCustomer: { id: 'C1', name: 'Cust', phone: '1' },
    isUpdatingOrder: false,
    orderId: null,
    originalOrderType: null,
    orderComment: '',
    orderLoading: false,
    menuLoading: false,
    profileLoading: false,
    isSending: false,
    error: null,
    isPaying: false,
    menuError: null,
    lastPayment: null,
  });
});

describe('Tiles layout helpers', () => {
  it('moves tiles and takes the course tab order from course tiles', () => {
    const tiles = [
      { type: 'course' as const, id: 'Drinks', size: '1x1' as const },
      { type: 'course' as const, id: 'Sweets', size: '1x1' as const },
    ];
    const moved = moveTile(tiles, 1, 0);
    expect(moved.map((tile) => tile.id)).toEqual(['Sweets', 'Drinks']);
    expect(moveTile(tiles, 0, -1)).toBe(tiles);
    expect(buildLayout(moved, ['Mains', 'Drinks']).courseOrder).toEqual(['Sweets', 'Drinks', 'Mains']);
  });
});

describe('Tiles mode', () => {
  it('adds on tap and changes the quantity in the bill', async () => {
    await renderMode();
    addTea();
    addTea();
    expect(lines()).toHaveLength(1);
    expect(lines()[0].quantity).toBe(2);
    fireEvent.click(screen.getByRole('button', { name: 'bill_lines.increase' }));
    expect(lines()[0].quantity).toBe(3);
  });

  it('filters by course and search', async () => {
    await renderMode();
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'cak' } });
    expect(screen.queryByRole('button', { name: /^Tea/ })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Drinks' }));
    expect(screen.getByRole('button', { name: /^Tea/ })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^Cake/ })).toBeNull();
  });

  it('sends the order and keeps the bill on screen', async () => {
    await renderMode();
    addTea();
    fireEvent.click(screen.getByRole('button', { name: 'register_extras.send' }));
    await waitFor(() => expect(usePOSStore.getState().savedInvoice?.name).toBe('INV-1'));
    expect(h.syncOrder).toHaveBeenCalledTimes(1);
    expect(screen.getByTestId('bill-line')).toBeInTheDocument();
  });

  it('pays over the grid with the bill still visible', async () => {
    usePOSStore.setState({ posProfile: profile({ enable_payment_without_printing: 1 }) });
    await renderMode();
    addTea();
    fireEvent.click(screen.getByRole('button', { name: 'payment.pay' }));
    const panel = await screen.findByRole('region', { name: 'payment.title' });
    expect(screen.getByTestId('bill-line')).toBeInTheDocument();
    fireEvent.click(within(panel).getByRole('button', { name: 'register_tiles.back_to_menu' }));
    expect(screen.queryByRole('region', { name: 'payment.title' })).toBeNull();
  });

  it('prints before submitting when the profile requires it', async () => {
    await renderMode();
    addTea();
    fireEvent.click(screen.getByRole('button', { name: 'payment.print_and_pay' }));
    const panel = await screen.findByRole('region', { name: 'payment.title' });
    fireEvent.click(within(panel).getByRole('button', { name: 'Cash' }));
    await act(async () => {
      fireEvent.click(within(panel).getByTestId('pay-button'));
    });

    await waitFor(() => expect(usePOSStore.getState().activeOrders).toHaveLength(0));
    expect(h.print).toHaveBeenCalled();
    const methods = h.post.mock.calls.map((call) => String(call[0]).split('.').pop());
    expect(methods).toEqual(['make_invoice', 'submit_order_invoice']);
  });

  it('locks a merged bill', async () => {
    act(() => usePOSStore.getState().loadSavedInvoice(invoice({ custom_merged_pos_invoice: 'INV-2' })));
    await renderMode();
    expect(screen.getByText('errors.merged_bill_locked')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'bill_lines.increase' })).toBeDisabled();
    addTea();
    expect(lines()[0].quantity).toBe(2);
  });

  it('hides layout editing from other users', async () => {
    await renderMode();
    expect(screen.queryByRole('button', { name: 'register_tiles.edit_layout' })).toBeNull();
  });

  it('reorders, resizes and saves the layout', async () => {
    h.user.roles = ['URY Manager'];
    const fetchPosProfile = vi.fn();
    usePOSStore.setState({ fetchPosProfile });
    h.saveLayout.mockResolvedValue({});
    withLayout([
      { type: 'course', id: 'Drinks', size: '1x1' },
      { type: 'course', id: 'Sweets', size: '1x1' },
      { type: 'item', id: 'tea', size: '1x1' },
    ]);
    await renderMode();
    fireEvent.click(screen.getByRole('button', { name: 'register_tiles.edit_layout' }));
    const first = screen.getAllByTestId('tile')[0];
    fireEvent.click(first);
    fireEvent.keyDown(first, { key: 'ArrowRight' });
    fireEvent.click(screen.getByRole('button', { name: 'register_tiles.large' }));
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'common.save' }));
    });

    const [name, layout] = h.saveLayout.mock.calls[0];
    expect(name).toBe('P');
    expect(layout.tiles.slice(0, 2)).toEqual([
      { type: 'course', id: 'Sweets', size: '1x1' },
      { type: 'course', id: 'Drinks', size: '2x2' },
    ]);
    expect(layout.courseOrder).toEqual(['Sweets', 'Drinks']);
    expect(fetchPosProfile).toHaveBeenCalled();
  });

  it('shows only item tiles by default, special dishes first and sold-out ones last', async () => {
    h.menu.mockResolvedValue([
      { item: 'tea', item_name: 'Tea', rate: 5, course: 'Drinks' },
      { item: 'cake', item_name: 'Cake', rate: 8, course: 'Sweets', special_dish: 1 },
      { item: 'ale', item_name: 'Ale', rate: 9, course: 'Drinks', special_dish: 1 },
    ]);
    vi.mocked(getItemAvailability).mockImplementation(async (params) =>
      (JSON.stringify(params).includes('"ale"') ? { sellable: false, available_qty: 0, reason_code: 'PLAN_EXHAUSTED' } : null) as never);
    await renderMode();
    await waitFor(() => expect(tileNames()[tileNames().length - 1]).toContain('Ale'));
    expect(tileNames()).toHaveLength(3);
    expect(tileNames()[0]).toContain('Cake');
    expect(screen.queryByTestId('tile-initial')).toBeNull();
    vi.mocked(getItemAvailability).mockImplementation(async () => null as never);
  });

  it('gives a course tile a colour and an initial', async () => {
    withLayout([{ type: 'course', id: 'Drinks', size: '1x1' }]);
    render(<TilesMode />);
    const initial = await screen.findByTestId('tile-initial');
    expect(initial).toHaveTextContent('D');
    expect(screen.getByTestId('tile').className).not.toMatch(/bg-card|bg-slate/);
  });

  it('falls back to the default tiles when the saved layout is not on this menu', async () => {
    withLayout([{ type: 'item', id: 'gone', size: '1x1' }]);
    await renderMode();
    expect(tileNames()).toHaveLength(2);
  });

  it('collapses the details once there are items and offers to add a customer', async () => {
    usePOSStore.setState({ selectedCustomer: null });
    await renderMode();
    const toggle = screen.getByRole('button', { name: /register_tiles.order_details/ });
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    addTea();
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(screen.getByRole('button', { name: 'register_tiles.add_customer' }));
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByRole('textbox', { name: 'customer-search' })).toHaveFocus();
  });

  it('has one order note button and mounts the related bills', async () => {
    await renderMode();
    expect(screen.getAllByRole('button', { name: 'cart.add_comment' })).toHaveLength(1);
    expect(screen.getByRole('button', { name: 'related-bill' })).toBeEnabled();
    expect(screen.getAllByRole('group', { name: 'bill_header.order_type' })).toHaveLength(1);
  });

  it('cannot leave or open a related bill while a payment runs', async () => {
    usePOSStore.setState({ posProfile: profile({ enable_payment_without_printing: 1 }) });
    await renderMode();
    addTea();
    fireEvent.click(screen.getByRole('button', { name: 'payment.pay' }));
    const panel = await screen.findByRole('region', { name: 'payment.title' });
    act(() => usePOSStore.setState({ isPaying: true }));
    expect(within(panel).getByRole('button', { name: 'register_tiles.back_to_menu' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'related-bill' })).toBeDisabled();
  });
});

describe('Tiles pay panel', () => {
  const openPay = async () => {
    usePOSStore.setState({ posProfile: profile({ enable_payment_without_printing: 1 }) });
    await renderMode();
    addTea();
    fireEvent.click(screen.getByRole('button', { name: 'payment.pay' }));
    return screen.findByRole('region', { name: 'payment.title' });
  };
  const load = (name: string) => act(() => usePOSStore.getState().loadSavedInvoice(invoice({ name })));

  it('has one pay button, and the bill leads back to the order', async () => {
    await openPay();
    expect(screen.getAllByRole('button', { name: 'payment.pay' })).toHaveLength(1);
    fireEvent.click(screen.getByRole('button', { name: 'register.back_to_order' }));
    expect(screen.queryByRole('region', { name: 'payment.title' })).toBeNull();
    expect(screen.getByRole('button', { name: 'payment.pay' })).toBeInTheDocument();
  });

  it('does not reopen by itself after another bill was opened', async () => {
    await openPay();
    load('INV-2');
    load('INV-1');
    expect(screen.queryByRole('region', { name: 'payment.title' })).toBeNull();
  });

  it('keeps a bill opened while the payment ran', async () => {
    let finish: (value: unknown) => void = () => {};
    h.post.mockImplementationOnce(() => new Promise((resolve) => { finish = resolve; }));
    const panel = await openPay();
    fireEvent.click(within(panel).getByRole('button', { name: 'Cash' }));
    fireEvent.click(within(panel).getByTestId('pay-button'));
    await waitFor(() => expect(h.post).toHaveBeenCalled());
    load('INV-2');
    await act(async () => finish({ message: {} }));
    await waitFor(() => expect(usePOSStore.getState().isPaying).toBe(false));
    expect(usePOSStore.getState().savedInvoice?.name).toBe('INV-2');
  });
});

describe('Tiles details folding', () => {
  it('folds the details again once the order is sent', async () => {
    await renderMode();
    addTea();
    const toggle = screen.getByRole('button', { name: /register_tiles.order_details/ });
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    fireEvent.click(screen.getByRole('button', { name: 'register_extras.send' }));
    await waitFor(() => expect(toggle).toHaveAttribute('aria-expanded', 'false'));
  });
});
