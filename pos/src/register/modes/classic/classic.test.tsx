import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const h = vi.hoisted(() => ({
  syncOrder: vi.fn(),
  fetchInvoice: vi.fn(),
  post: vi.fn(),
  print: vi.fn(),
  fetchOrders: vi.fn(),
}));

vi.mock('../../../i18n', () => ({ t: (key: string) => key }));
vi.mock('@ury/core', async (original) => ({
  ...(await original<typeof import('@ury/core')>()),
  call: { post: h.post, get: vi.fn().mockResolvedValue({ message: { has_permission: false } }) },
}));
vi.mock('../../../store/root-store', () => {
  const state = {
    user: { name: 'u1', roles: [] },
    orders: [{ name: 'INV-9', restaurant_table: 'T4', customer: 'C9', grand_total: 9, rounded_total: 9 }],
    selectedStatus: 'Draft',
    orderSearchQuery: '',
    orderLoading: false,
    error: null,
    fetchOrders: h.fetchOrders,
    setSelectedStatus: vi.fn(),
    setOrderSearchQuery: vi.fn(),
  };
  return {
    useRootStore: Object.assign((select?: (s: typeof state) => unknown) => (select ? select(state) : state), {
      getState: () => state,
    }),
  };
});
vi.mock('../../../lib/menu-api', () => {
  const menu = vi.fn().mockResolvedValue([{ item: 'tea', item_name: 'Tea', rate: 5, course: 'Drinks' }]);
  return { getRestaurantMenu: menu, getAggregatorMenu: menu };
});
vi.mock('../../../lib/order-api', () => ({
  syncOrder: h.syncOrder,
  getTableOrder: vi.fn().mockResolvedValue({ message: null }),
  fetchInvoiceByName: h.fetchInvoice,
  orderCommentForSync: (comment: string) => comment,
}));
vi.mock('../../../lib/register-api', () => ({
  previewOrderTotals: vi.fn().mockRejectedValue(new Error('offline')),
  previewBillDiscount: vi.fn(),
  getLoyaltyInfo: vi.fn().mockResolvedValue(null),
  getDeliveryRiders: vi.fn().mockResolvedValue([]),
  setDeliveryRider: vi.fn(),
}));
vi.mock('../../../lib/print', () => ({
  openPrintWindow: vi.fn(() => ({ close: vi.fn() })),
  openCashDrawer: vi.fn(),
  printOrder: h.print,
  PrintBlockedError: class extends Error {},
}));
vi.mock('../../../lib/kot-status-api', () => ({ getOrderKotStatus: vi.fn().mockResolvedValue({ items: {} }) }));
vi.mock('../../../lib/use-menu-availability', () => ({
  useMenuAvailability: () => ({ availabilityMap: {}, refetchItem: vi.fn() }),
  sortMenuItemsByAvailability: (items: unknown[]) => items,
}));
vi.mock('../../../components/ProductDialog', () => ({ default: () => <div data-testid="product-dialog" /> }));
vi.mock('../../../components/CustomerPicker', () => ({ CustomerPicker: () => null }));
vi.mock('../../../components/TableSelectionDialog', () => ({ default: () => <div data-testid="table-dialog" /> }));

import type { POSInvoice } from '../../../lib/order-api';
import { usePOSStore } from '../../../store/pos-store';
import ClassicMode from './index';

const store = () => usePOSStore.getState();
const invoice = (over: Partial<POSInvoice> = {}) =>
  ({
    name: 'INV-1',
    order_type: 'Take Away',
    customer: 'C1',
    docstatus: 0,
    grand_total: 5,
    rounded_total: 5,
    items: [{ name: 'r1', item_code: 'tea', item_name: 'Tea', qty: 1, rate: 5, reservation_line_key: 'a' }],
    ...over,
  }) as unknown as POSInvoice;

const addTea = () => fireEvent.click(screen.getByTestId('item-key'));
const typeKey = (name: string) =>
  within(screen.getByRole('group', { name: 'pos_mode.classic.send_as' })).getByRole('button', { name: new RegExp(name) });
const strip = () => within(screen.getByRole('region', { name: 'pos_mode.classic.payment' }));

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  h.syncOrder.mockResolvedValue({ message: invoice() });
  h.post.mockResolvedValue({ message: {} });
  h.print.mockResolvedValue(undefined);
  h.fetchInvoice.mockResolvedValue(invoice());
  usePOSStore.setState({
    posProfile: { name: 'P', branch: 'B', company: 'Co', cashier: 'u1' } as never,
    menuItems: [{ id: 'tea', item: 'tea', name: 'Tea', price: 5, image: null, course: 'Drinks' }] as never,
    categories: [],
    paymentModes: ['Cash', 'Card'],
    fetchMenuItems: vi.fn().mockResolvedValue(undefined),
    fetchPaymentModes: vi.fn().mockResolvedValue(undefined),
    selectedCategory: '',
    searchQuery: '',
    quickFilter: 'all',
    selectedOrderType: 'Take Away',
    selectedTable: null,
    selectedRoom: null,
    selectedAggregator: null,
    selectedCustomer: { id: 'C1', name: 'Cust', phone: '1' },
    isUpdatingOrder: false,
    orderId: null,
    originalOrderType: null,
    savedInvoice: null,
    activeOrders: [],
    orderComment: '',
    noOfPax: 1,
    lastModifiedTime: null,
    orderLoading: false,
    menuLoading: false,
    profileLoading: false,
    error: null,
  });
});

describe('Classic mode', () => {
  it('adds an item and changes the quantity of the selected line', () => {
    render(<ClassicMode />);
    addTea();
    expect(screen.getAllByTestId('classic-line')).toHaveLength(1);

    const keys = within(screen.getByRole('group', { name: 'pos_mode.classic.line_keys' }));
    fireEvent.click(keys.getByRole('button', { name: 'bill_lines.increase' }));
    expect(store().activeOrders[0].quantity).toBe(2);

    fireEvent.click(keys.getByRole('button', { name: 'pos_mode.classic.qty' }));
    fireEvent.change(screen.getByRole('spinbutton', { name: 'bill_lines.quantity' }), { target: { value: '5' } });
    fireEvent.click(screen.getByRole('button', { name: 'common.apply' }));
    expect(store().activeOrders[0].quantity).toBe(5);
  });

  it('sends with the order type key', async () => {
    render(<ClassicMode />);
    addTea();
    fireEvent.click(typeKey('order_types.take_away'));
    await waitFor(() => expect(h.syncOrder).toHaveBeenCalled());
    expect(h.syncOrder.mock.calls[0][0].order_type).toBe('Take Away');
  });

  it('asks for a table before sending Dine In', async () => {
    render(<ClassicMode />);
    addTea();
    fireEvent.click(typeKey('order_types.dine_in'));
    await waitFor(() => expect(screen.getByTestId('table-dialog')).toBeInTheDocument());
    expect(h.syncOrder).not.toHaveBeenCalled();
  });

  it('sends from a cash key, then prints and pays on the same screen', async () => {
    render(<ClassicMode />);
    addTea();
    fireEvent.click(strip().getByRole('button', { name: 'payment.exact' }));

    const pay = await screen.findByTestId('classic-pay');
    expect(h.syncOrder).toHaveBeenCalledTimes(1);
    expect(pay).toHaveTextContent('payment.print_and_pay');
    expect(strip().getByRole('spinbutton', { name: 'Cash' })).toHaveValue(5);

    fireEvent.click(pay);
    await waitFor(() => expect(h.post).toHaveBeenCalledTimes(2));
    expect(h.print).toHaveBeenCalled();
    expect(h.post.mock.calls[0][1]).toMatchObject({ invoice: 'INV-1', submit_invoice: 0 });
    await waitFor(() => expect(store().activeOrders).toHaveLength(0));
  });

  it('pays a printed bill without printing again and shows the change', async () => {
    render(<ClassicMode />);
    store().loadSavedInvoice(invoice({ invoice_printed: 1 }));
    const pay = await screen.findByTestId('classic-pay');
    fireEvent.change(strip().getByRole('spinbutton', { name: 'Cash' }), { target: { value: '10' } });
    fireEvent.click(pay);
    expect(await screen.findByTestId('classic-change')).toHaveTextContent('payment.change_due');
    expect(h.print).not.toHaveBeenCalled();
    expect(h.post.mock.calls[0][1]).toMatchObject({ submit_invoice: 1 });
  });

  it('recalls an open bill with one tap', async () => {
    render(<ClassicMode />);
    fireEvent.click(screen.getByRole('button', { name: /T4/ }));
    await waitFor(() => expect(h.fetchInvoice).toHaveBeenCalledWith('INV-9'));
    await waitFor(() => expect(screen.getAllByTestId('classic-line')).toHaveLength(1));
  });

  it('locks a merged bill', async () => {
    render(<ClassicMode />);
    store().loadSavedInvoice(invoice({ custom_merged_pos_invoice: 'INV-2', custom_merged_total: 4 }));
    await screen.findByTestId('classic-line');
    const keys = within(screen.getByRole('group', { name: 'pos_mode.classic.line_keys' }));
    for (const button of keys.getAllByRole('button')) expect(button).toBeDisabled();
    expect(screen.getByText('errors.merged_bill_locked')).toBeInTheDocument();
    expect(typeKey('order_types.delivery')).toBeDisabled();
  });
});
