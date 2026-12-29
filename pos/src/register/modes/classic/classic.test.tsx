import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const h = vi.hoisted(() => ({
  syncOrder: vi.fn(),
  fetchInvoice: vi.fn(),
  post: vi.fn(),
  print: vi.fn(),
  openBills: vi.fn(),
  searchBills: vi.fn(),
  splitGroup: vi.fn(),
  availability: {} as Record<string, { sellable: boolean }>,
}));

vi.mock('../../../i18n', () => ({ t: (key: string) => key }));
vi.mock('@ury/core', async (original) => ({
  ...(await original<typeof import('@ury/core')>()),
  call: { post: h.post, get: vi.fn().mockResolvedValue({ message: { has_permission: false } }) },
}));
vi.mock('../../../store/root-store', () => {
  const state = { user: { name: 'u1', roles: [] } };
  return {
    useRootStore: Object.assign((select?: (s: typeof state) => unknown) => (select ? select(state) : state), {
      getState: () => state,
    }),
  };
});
vi.mock('../../../lib/invoice-api', async (original) => ({
  ...(await original<typeof import('../../../lib/invoice-api')>()),
  getPOSInvoices: h.openBills,
  searchPosInvoice: h.searchBills,
  getSplitGroup: h.splitGroup,
  getPOSInvoiceItems: vi.fn().mockResolvedValue({ items: [], taxes: [] }),
}));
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
vi.mock('../../../lib/use-menu-availability', async (original) => ({
  ...(await original<typeof import('../../../lib/use-menu-availability')>()),
  useMenuAvailability: () => ({ availabilityMap: h.availability, refetchItem: vi.fn() }),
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
  h.availability = {};
  localStorage.clear();
  h.syncOrder.mockResolvedValue({ message: invoice() });
  h.post.mockResolvedValue({ message: {} });
  h.print.mockResolvedValue(undefined);
  h.fetchInvoice.mockResolvedValue(invoice());
  h.openBills.mockResolvedValue({
    invoices: [{ name: 'INV-9', restaurant_table: 'T4', order_type: 'Dine In', customer: 'C9', grand_total: 9, rounded_total: 9 }],
    hasMore: false,
  });
  h.splitGroup.mockResolvedValue({ invoices: [] });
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
    isPaying: false,
    isSending: false,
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
    fireEvent.click(await screen.findByRole('button', { name: /T4/ }));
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

  it('keeps one way to pay: the bill column has Send and New only', async () => {
    render(<ClassicMode />);
    addTea();
    const column = within(screen.getByRole('region', { name: 'pos_mode.classic.bill' }));
    expect(column.getByRole('button', { name: 'register_extras.send' })).toBeEnabled();
    expect(column.getByRole('button', { name: 'cart.new_order' })).toBeEnabled();
    expect(column.queryByRole('button', { name: /payment\.(pay|print_and_pay)/ })).not.toBeInTheDocument();
    fireEvent.click(column.getByRole('button', { name: 'cart.new_order' }));
    fireEvent.click(await screen.findByRole('button', { name: 'register_extras.discard_confirm' }));
    expect(store().activeOrders).toHaveLength(0);
  });

  it('does not put focus on Pay for a bill that is only opened', async () => {
    render(<ClassicMode />);
    addTea();
    fireEvent.click(strip().getByRole('button', { name: 'payment.exact' }));
    await screen.findByTestId('classic-pay');
    store().resetOrderState();
    store().loadSavedInvoice(invoice({ name: 'INV-3' }));
    const pay = await screen.findByTestId('classic-pay');
    expect(pay).not.toHaveFocus();
  });

  it('labels open bills by table or type and pages the list', async () => {
    h.openBills.mockResolvedValue({
      invoices: [{ name: 'INV-7', restaurant_table: null, order_type: 'Delivery', customer: 'C7', grand_total: 7, rounded_total: 7 }],
      hasMore: true,
    });
    render(<ClassicMode />);
    expect(await screen.findByRole('button', { name: /order_types\.delivery/ })).toBeInTheDocument();
    expect(h.openBills).toHaveBeenCalledWith(expect.objectContaining({ status: 'Outstanding' }));
    fireEvent.click(screen.getByRole('button', { name: 'pos_mode.classic.load_more' }));
    await waitFor(() => expect(h.openBills).toHaveBeenLastCalledWith(expect.objectContaining({ limit_start: 1 })));
  });

  it('shows the split group of the open bill', async () => {
    render(<ClassicMode />);
    store().loadSavedInvoice(invoice({ custom_split_group: 'G1' }));
    expect(await screen.findByTestId('related-bills')).toBeInTheDocument();
  });

  it('blocks opening, new order and type changes while paying', async () => {
    render(<ClassicMode />);
    addTea();
    const chip = await screen.findByRole('button', { name: /T4/ });
    act(() => usePOSStore.setState({ isPaying: true }));
    expect(chip).toBeDisabled();
    expect(screen.getByRole('button', { name: 'cart.new_order' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'bill_actions.more' })).toBeDisabled();
    expect(typeKey('order_types.delivery')).toBeDisabled();
    const keys = within(screen.getByRole('group', { name: 'pos_mode.classic.line_keys' }));
    for (const button of keys.getAllByRole('button')) expect(button).toBeDisabled();
  });

  it('uses the header without its type buttons, and marks bill rows in a grid', () => {
    render(<ClassicMode />);
    addTea();
    expect(screen.queryByRole('group', { name: 'bill_header.order_type' })).not.toBeInTheDocument();
    expect(screen.getByRole('grid')).toBeInTheDocument();
    expect(screen.getByTestId('classic-line')).toHaveAttribute('aria-selected', 'true');
  });

  it('puts sold-out items after the ones that can be sold', () => {
    h.availability = { apple: { sellable: false } };
    usePOSStore.setState({
      menuItems: [
        { id: 'apple', item: 'apple', name: 'Apple', price: 5, image: null, course: 'Drinks' },
        { id: 'tea', item: 'tea', name: 'Tea', price: 5, image: null, course: 'Drinks' },
      ] as never,
    });
    render(<ClassicMode />);
    const keys = screen.getAllByTestId('item-key');
    expect(keys[0]).toHaveTextContent('Tea');
    expect(keys[1]).toHaveAttribute('aria-disabled', 'true');
  });
});

describe('Classic mode review fixes', () => {
  it('keeps the bill open after Send, from the bill column and from a type key', async () => {
    render(<ClassicMode />);
    addTea();
    fireEvent.click(screen.getByRole('button', { name: 'register_extras.send' }));
    await screen.findByTestId('classic-pay');
    expect(store().savedInvoice?.name).toBe('INV-1');
    expect(screen.getAllByTestId('classic-line')).toHaveLength(1);

    fireEvent.click(screen.getByRole('button', { name: 'cart.new_order' }));
    // A new order starts from an empty store; put back what the next one needs.
    act(() => usePOSStore.setState({
      menuItems: [{ id: 'tea', item: 'tea', name: 'Tea', price: 5, image: null, course: 'Drinks' }] as never,
      selectedOrderType: 'Take Away',
      selectedCustomer: { id: 'C1', name: 'Cust', phone: '1' },
    }));
    addTea();
    h.syncOrder.mockResolvedValue({ message: invoice({ name: 'INV-2' }) });
    fireEvent.click(typeKey('order_types.take_away'));
    await waitFor(() => expect(store().savedInvoice?.name).toBe('INV-2'));
    expect(screen.getAllByTestId('classic-line')).toHaveLength(1);
  });

  it('tells open bills apart by number and customer', async () => {
    h.openBills.mockResolvedValue({
      invoices: [{ name: 'URY-02801', restaurant_table: null, order_type: 'Delivery', customer: 'Asha', grand_total: 7, rounded_total: 7 }],
      hasMore: false,
    });
    render(<ClassicMode />);
    const chip = await screen.findByRole('button', { name: /order_types\.delivery #02801/ });
    expect(chip).toHaveTextContent('Asha');
    expect(h.openBills).toHaveBeenCalledWith(expect.objectContaining({ newest_first: 1 }));
  });

  it('offers to clear a bill search that matches nothing', async () => {
    h.searchBills.mockResolvedValue({ data: [] });
    render(<ClassicMode />);
    const search = screen.getByRole('searchbox');
    fireEvent.change(search, { target: { value: 'zzz' } });
    expect(await screen.findByText('pos_mode.classic.no_match')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'pos_mode.classic.clear_search' }));
    expect(search).toHaveValue('');
    expect(await screen.findByRole('button', { name: /T4/ })).toBeInTheDocument();
  });

  it('clears the bill search once a bill is opened', async () => {
    h.searchBills.mockResolvedValue({
      data: [{ name: 'INV-9', restaurant_table: 'T7', order_type: 'Dine In', customer: 'C9', grand_total: 9 }],
    });
    render(<ClassicMode />);
    const search = screen.getByRole('searchbox');
    fireEvent.change(search, { target: { value: 'INV' } });
    fireEvent.click(await screen.findByRole('button', { name: /T7/ }));
    await waitFor(() => expect(search).toHaveValue(''));
  });

  it('gives a discount key before the order is sent', async () => {
    usePOSStore.setState({ posProfile: { name: 'P', cashier: 'u1', enable_discount: 1 } as never });
    render(<ClassicMode />);
    addTea();
    fireEvent.click(strip().getByRole('button', { name: 'payment.discount' }));
    await screen.findByTestId('classic-pay');
    expect(h.syncOrder).toHaveBeenCalledTimes(1);
    expect(strip().getByRole('spinbutton', { name: 'payment.discount' })).toHaveFocus();
  });

  it('selects a payment amount on focus so typing replaces it', async () => {
    const select = vi.spyOn(HTMLInputElement.prototype, 'select');
    render(<ClassicMode />);
    act(() => store().loadSavedInvoice(invoice({ invoice_printed: 1 })));
    const card = await screen.findByRole('spinbutton', { name: 'Card' });
    fireEvent.focus(card);
    await waitFor(() => expect(select.mock.contexts).toContain(card));
    select.mockRestore();
  });

  it('shows why card or UPI above the amount due cannot be paid', async () => {
    render(<ClassicMode />);
    act(() => store().loadSavedInvoice(invoice({ invoice_printed: 1 })));
    fireEvent.change(await screen.findByRole('spinbutton', { name: 'Card' }), { target: { value: '50' } });
    expect(strip().getByRole('alert')).not.toBeEmptyDOMElement();
    expect(screen.getByTestId('classic-pay')).toBeDisabled();
  });

  it('says Send only on the type keys that can be used', () => {
    render(<ClassicMode />);
    addTea();
    expect(typeKey('order_types.delivery')).toHaveTextContent('register_extras.send');
    act(() => usePOSStore.setState({ isPaying: true }));
    expect(typeKey('order_types.delivery')).not.toHaveTextContent('register_extras.send');
  });

  it('shortens why an item is unavailable and keeps the full reason as a tooltip', () => {
    h.availability = { tea: { sellable: false, reason_code: 'BLOCKING_COMPONENT' } } as never;
    render(<ClassicMode />);
    const key = screen.getByTestId('item-key');
    expect(key).toHaveTextContent('menu.unavailable');
    expect(key).toHaveAttribute('title', 'Tea: menu.availability.temporarily');
  });
});
