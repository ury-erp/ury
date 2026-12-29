import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const h = vi.hoisted(() => ({
  syncOrder: vi.fn(),
  menu: vi.fn(),
  fetch: vi.fn(),
  post: vi.fn(),
  print: vi.fn(),
  openBills: vi.fn(),
  search: vi.fn(),
  availability: {} as Record<string, unknown>,
  toast: { success: vi.fn(), error: vi.fn() },
}));

vi.mock('../../../i18n', () => ({ t: (key: string) => key }));
vi.mock('@ury/core', async importOriginal => ({
  ...(await importOriginal<typeof import('@ury/core')>()),
  call: { get: vi.fn().mockResolvedValue({}), post: h.post },
}));
vi.mock('@ury/ui', async importOriginal => ({
  ...(await importOriginal<typeof import('@ury/ui')>()),
  showToast: h.toast,
}));
vi.mock('../../../store/root-store', () => {
  const state = { user: { name: 'u1', roles: [] } };
  return {
    useRootStore: Object.assign((select: (s: typeof state) => unknown) => select(state), { getState: () => state }),
  };
});
vi.mock('../../../lib/invoice-api', async importOriginal => ({
  ...(await importOriginal<typeof import('../../../lib/invoice-api')>()),
  getPOSInvoices: h.openBills,
  searchPosInvoice: h.search,
  getSplitGroup: vi.fn().mockResolvedValue({ message: [] }),
}));
vi.mock('../../../lib/menu-api', () => ({ getRestaurantMenu: h.menu, getAggregatorMenu: h.menu }));
vi.mock('../../../lib/order-api', () => ({
  syncOrder: h.syncOrder,
  getTableOrder: vi.fn(),
  fetchInvoiceByName: h.fetch,
  orderCommentForSync: (comment: string) => comment,
}));
vi.mock('../../../lib/register-api', () => ({
  previewOrderTotals: vi.fn().mockRejectedValue(new Error('offline')),
  previewBillDiscount: vi.fn(),
  getDeliveryRiders: vi.fn().mockResolvedValue([]),
  getLoyaltyInfo: vi.fn().mockResolvedValue(null),
}));
vi.mock('../../../lib/payment-api', () => ({ getPaymentModes: vi.fn().mockResolvedValue(['Cash', 'Card']) }));
vi.mock('../../../lib/print', () => ({
  printOrder: h.print,
  openPrintWindow: vi.fn(() => ({ close: vi.fn() })),
  openCashDrawer: vi.fn(),
  PrintBlockedError: class extends Error {},
}));
vi.mock('../../../lib/availability-api', async importOriginal => ({
  ...(await importOriginal<typeof import('../../../lib/availability-api')>()),
  getItemAvailability: vi.fn().mockResolvedValue({ sellable: true }),
}));
vi.mock('../../../lib/use-menu-availability', () => {
  const value = { availabilityMap: h.availability, refetchItem: vi.fn() };
  return { useMenuAvailability: () => value, sortMenuItemsByAvailability: (items: unknown[]) => items };
});
vi.mock('../../../lib/kot-status-api', () => ({ getOrderKotStatus: vi.fn().mockResolvedValue({ items: {} }) }));
vi.mock('../../../components/CustomerPicker', () => ({ CustomerPicker: () => <input aria-label="customer" /> }));
vi.mock('../../../components/ProductDialog', () => ({ default: () => <div data-testid="product-dialog" /> }));

import type { POSInvoice } from '../../../lib/order-api';
import { usePOSStore, type MenuItem } from '../../../store/pos-store';
import { useRegisterDialogs } from '../../engine/gaps/useRegisterActions';
import { parseCommand, pickItem, searchItems } from './command';
import KeyboardMode from './index';

const entry = (item: string, name: string, price = 5) => ({ id: item, item, name, price, course: 'c', quantity: 0 });
const MENU = [entry('101', 'Tea'), entry('102', 'Coffee', 8), entry('1010', 'Cake', 9)] as unknown as MenuItem[];

const invoice = (over: Partial<POSInvoice> = {}) =>
  ({
    name: 'INV-1',
    order_type: 'Take Away',
    customer: 'C1',
    docstatus: 0,
    status: 'Draft',
    net_total: 5,
    grand_total: 5,
    rounded_total: 5,
    items: [{ name: 'r1', item_code: '101', item_name: 'Tea', qty: 1, rate: 5 }],
    ...over,
  }) as unknown as POSInvoice;

const store = () => usePOSStore.getState();
const box = () => screen.getByRole('combobox', { name: 'register_keys.command_label' });
const enter = (value: string) => {
  fireEvent.change(box(), { target: { value } });
  fireEvent.keyDown(box(), { key: 'Enter' });
};
const press = (key: string, more: Record<string, unknown> = {}) => fireEvent.keyDown(box(), { key, ...more });
const cart = () => store().activeOrders.map(line => [line.item, line.quantity]);

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  Object.keys(h.availability).forEach(key => delete h.availability[key]);
  useRegisterDialogs.setState({ confirmNew: false, paying: null });
  h.menu.mockResolvedValue([]);
  h.post.mockResolvedValue({});
  h.print.mockResolvedValue('socket');
  h.openBills.mockResolvedValue({ invoices: [], hasMore: false });
  usePOSStore.setState({
    isPaying: false,
    lastPayment: null,
    menuError: null,
    posProfile: { name: 'P', branch: 'B', company: 'Co', cashier: 'u1' } as never,
    menuItems: MENU,
    categories: [],
    selectedCategory: '',
    searchQuery: '',
    quickFilter: 'all',
    menuLoading: false,
    profileLoading: false,
    orderLoading: false,
    error: null,
    isSending: false,
    paymentModes: ['Cash', 'Card'],
    fetchPaymentModes: vi.fn(),
    fetchMenuItems: vi.fn(),
    selectedOrderType: 'Take Away',
    selectedTable: null,
    selectedCustomer: { id: 'C1', name: 'Cust', phone: '1' },
    selectedAggregator: null,
    isUpdatingOrder: false,
    orderId: null,
    originalOrderType: null,
    savedInvoice: null,
    activeOrders: [],
    orderComment: '',
    noOfPax: 1,
    lastModifiedTime: null,
  });
});

describe('command parsing', () => {
  it('reads quantities and prefers exact codes', () => {
    expect(parseCommand('3*101')).toEqual({ kind: 'add', qty: 3, term: '101' });
    expect(parseCommand('*0.5')).toEqual({ kind: 'set', qty: 0.5, term: '' });
    expect(searchItems(MENU, '101').map(item => item.item)).toEqual(['101', '1010']);
    // A partial number matching two codes adds nothing.
    expect(pickItem(searchItems(MENU, '10'), '10', 0, false)).toBeNull();
    expect(pickItem(searchItems(MENU, 'cof'), 'cof', 0, false)?.item).toBe('102');
  });
});

describe('Keyboard mode', () => {
  it('adds by code, name and quantity, then changes the quantity', () => {
    render(<KeyboardMode />);
    expect(box()).toHaveFocus();

    enter('101');
    enter('3*102');
    expect(cart()).toEqual([['101', 1], ['102', 3]]);
    expect(box()).toHaveValue('');

    press('-');
    expect(cart()[1]).toEqual(['102', 2]);
    press('ArrowUp');
    press('+');
    expect(cart()[0]).toEqual(['101', 2]);
    enter('*7');
    expect(cart()[0]).toEqual(['101', 7]);
    press('Delete');
    expect(cart()).toEqual([['102', 2]]);
  });

  it('keeps an unknown scan out of the bill', () => {
    render(<KeyboardMode />);
    enter('999');
    expect(cart()).toEqual([]);
    expect(h.toast.error).toHaveBeenCalledWith('register_keys.no_match');
  });

  it('ignores keys while a dialog or another field has focus', () => {
    usePOSStore.setState({ activeOrders: [] });
    render(<KeyboardMode />);
    enter('101');

    fireEvent.keyDown(screen.getByLabelText('customer'), { key: 'F2' });
    expect(useRegisterDialogs.getState().confirmNew).toBe(false);

    press('F2');
    expect(useRegisterDialogs.getState().confirmNew).toBe(true);
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    fireEvent.keyDown(document.body, { key: 'F8' });
    expect(h.syncOrder).not.toHaveBeenCalled();
  });

  it('shows why an action is unavailable', () => {
    render(<KeyboardMode />);
    const legend = screen.getByRole('navigation', { name: 'register_keys.legend' });
    const send = within(legend).getByRole('button', { name: /register_extras.send/ });
    expect(send).toHaveAttribute('aria-disabled', 'true');
    fireEvent.click(send);
    expect(h.toast.error).toHaveBeenCalledWith('errors.empty_order');
  });

  it('sends with F8', async () => {
    h.syncOrder.mockResolvedValue({ message: invoice() });
    render(<KeyboardMode />);
    enter('101');
    press('F8');
    await waitFor(() => expect(store().savedInvoice?.name).toBe('INV-1'));
    expect(h.syncOrder).toHaveBeenCalledTimes(1);
  });

  it('prints and pays with the amount then Enter', async () => {
    h.syncOrder.mockResolvedValue({ message: invoice() });
    h.fetch.mockResolvedValue(invoice());
    render(<KeyboardMode />);
    enter('101');
    press('F10');

    const cash = await screen.findByRole('spinbutton', { name: 'Cash' });
    await waitFor(() => expect(cash).toHaveFocus());
    fireEvent.change(cash, { target: { value: '10' } });
    await act(async () => {
      fireEvent.keyDown(cash, { key: 'Enter' });
    });

    await waitFor(() => expect(h.post).toHaveBeenCalledTimes(2));
    expect(h.post.mock.calls.map(call => call[1].submit_invoice)).toEqual([0, undefined]);
    expect(h.post.mock.calls[0][1].payments).toEqual([{ mode_of_payment: 'Cash', amount: 10 }]);
    expect(h.print).toHaveBeenCalled();
    await waitFor(() => expect(cart()).toEqual([]));
    expect(screen.getByText('payment.change_due')).toBeInTheDocument();
    expect(box()).toHaveFocus();
  });

  it('pays without printing when the profile allows it', async () => {
    usePOSStore.setState({
      posProfile: { name: 'P', cashier: 'u1', enable_payment_without_printing: 1 } as never,
    });
    h.syncOrder.mockResolvedValue({ message: invoice() });
    render(<KeyboardMode />);
    enter('101');
    press('y', { code: 'KeyY', altKey: true });
    const cash = await screen.findByRole('spinbutton', { name: 'Cash' });
    fireEvent.click(screen.getByRole('checkbox'));
    await act(async () => {
      fireEvent.keyDown(cash, { key: 'Enter' });
    });
    await waitFor(() => expect(h.post).toHaveBeenCalledTimes(1));
    expect(h.post.mock.calls[0][1].submit_invoice).toBe(1);
    expect(h.print).not.toHaveBeenCalled();
  });

  it('locks a merged bill', () => {
    act(() => store().loadSavedInvoice(invoice({ custom_merged_pos_invoice: 'INV-2' })));
    render(<KeyboardMode />);
    expect(screen.getByText('errors.merged_bill_locked')).toBeInTheDocument();
    enter('102');
    press('-');
    press('Delete');
    expect(cart()).toEqual([['101', 1]]);
    expect(h.toast.error).toHaveBeenCalledWith('errors.merged_bill_locked');
  });
});

describe('Keyboard mode fixes', () => {
  const openPay = async () => {
    h.syncOrder.mockResolvedValue({ message: invoice() });
    h.fetch.mockResolvedValue(invoice());
    render(<KeyboardMode />);
    enter('101');
    press('F10');
    const cash = await screen.findByRole('spinbutton', { name: 'Cash' });
    await waitFor(() => expect(cash).toHaveFocus());
    return cash;
  };

  it('keeps the pay panel open while the payment runs', async () => {
    const cash = await openPay();
    act(() => { usePOSStore.setState({ isPaying: true }); });

    const cancel = screen.getByRole('button', { name: /common.cancel/ });
    expect(cancel).toBeDisabled();
    fireEvent.keyDown(cash, { key: 'Escape' });
    press('Escape');
    fireEvent.change(box(), { target: { value: '1' } });
    expect(screen.getByRole('spinbutton', { name: 'Cash' })).toBeInTheDocument();
    press('F2');
    expect(useRegisterDialogs.getState().confirmNew).toBe(false);
    expect(h.toast.error).toHaveBeenCalledWith('errors.payment_in_progress');

    act(() => { usePOSStore.setState({ isPaying: false }); });
    fireEvent.keyDown(box(), { key: 'Escape' });
    fireEvent.keyDown(box(), { key: 'Escape' });
    expect(screen.queryByRole('spinbutton', { name: 'Cash' })).not.toBeInTheDocument();
  });

  it('finds the discount field by its marker: F7 focuses it and Enter applies', async () => {
    usePOSStore.setState({
      posProfile: { name: 'P', cashier: 'u1', enable_discount: 1 } as never,
    });
    await openPay();
    press('F7');
    const discount = screen.getByRole('spinbutton', { name: 'payment.discount' });
    expect(discount).toHaveFocus();
    const apply = screen.getByRole('button', { name: 'common.apply' });
    const clicked = vi.fn();
    apply.addEventListener('click', clicked);
    fireEvent.keyDown(discount, { key: 'Enter' });
    expect(clicked).toHaveBeenCalledTimes(1);
    expect(h.post).not.toHaveBeenCalled();
  });

  it('claims the list only while it is shown', async () => {
    render(<KeyboardMode />);
    expect(box()).toHaveAttribute('aria-expanded', 'true');
    expect(box()).toHaveAttribute('aria-controls', 'keyboard-results');
    fireEvent.change(box(), { target: { value: 'zzz' } });
    expect(box()).toHaveAttribute('aria-expanded', 'false');
    expect(box()).not.toHaveAttribute('aria-controls');
  });

  it('drives the header for the type, table and customer keys', () => {
    render(<KeyboardMode />);
    press('F3');
    expect(screen.getByRole('button', { pressed: true, name: /take_away|Take Away/i })).toHaveFocus();
    press('c', { code: 'KeyC', altKey: true });
    expect(screen.getByLabelText('customer')).toHaveFocus();
  });

  it('lists sold-out items last', () => {
    h.availability['101'] = { sellable: false };
    render(<KeyboardMode />);
    const names = () => screen.getAllByRole('option').map(option => option.id);
    expect(names()).toEqual(['keyboard-item-102', 'keyboard-item-1010', 'keyboard-item-101']);
    fireEvent.change(box(), { target: { value: '10' } });
    expect(names()[2]).toBe('keyboard-item-101');
  });

  it('shows the bill as a table', () => {
    render(<KeyboardMode />);
    enter('2*101');
    const table = screen.getByRole('table');
    expect(within(table).getAllByRole('columnheader').map(cell => cell.textContent))
      .toEqual(['register_keys.col_item', 'register_keys.col_qty', 'register_keys.col_amount']);
    expect(within(table).getByRole('spinbutton')).toHaveValue(2);
    expect(within(table).getByText(/10/)).toBeInTheDocument();
  });

  it('drops the code column when codes only repeat names', () => {
    render(<KeyboardMode />);
    expect(screen.getAllByTestId('item-code')).toHaveLength(3);
    act(() => { usePOSStore.setState({ menuItems: [entry('Tea', 'Tea')] as unknown as MenuItem[] }); });
    expect(screen.queryByTestId('item-code')).not.toBeInTheDocument();
  });

  it('opens an outstanding bill from the keyboard, asking before dropping lines', async () => {
    h.openBills.mockResolvedValue({
      invoices: [{ name: 'INV-1', customer: 'C1', order_type: 'Take Away', rounded_total: 5 }],
      hasMore: false,
    });
    h.fetch.mockResolvedValue(invoice());
    render(<KeyboardMode />);
    enter('102');
    press('r', { code: 'KeyR', altKey: true });
    const search = screen.getByRole('textbox', { name: 'register_keys.search_bills' });
    await screen.findByText('INV-1');
    await act(async () => { fireEvent.keyDown(search, { key: 'Enter' }); });
    expect(cart()).toEqual([['102', 1]]);
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'register_extras.discard_confirm' }));
    });
    expect(store().savedInvoice?.name).toBe('INV-1');
    expect(cart()).toEqual([['101', 1]]);
  });
});

describe('Keyboard pay panel buttons', () => {
  it('leaves the bill side only the way back', async () => {
    h.syncOrder.mockResolvedValue({ message: invoice() });
    render(<KeyboardMode />);
    enter('101');
    press('F10');
    await screen.findByRole('spinbutton', { name: 'Cash' });
    expect(screen.queryByRole('button', { name: 'payment.print_and_pay', hidden: false })).toBe(screen.getByTestId('pay-button'));
    fireEvent.click(screen.getByRole('button', { name: 'register.back_to_order' }));
    expect(screen.queryByRole('spinbutton', { name: 'Cash' })).not.toBeInTheDocument();
  });
});

describe('Keyboard item codes', () => {
  it('shows a code after the name only where it differs', () => {
    usePOSStore.setState({ menuItems: [entry('101', 'Tea'), entry('Cake', 'Cake')] as unknown as MenuItem[] });
    render(<KeyboardMode />);
    const codes = screen.getAllByTestId('item-code');
    expect(codes.map(code => code.textContent)).toEqual(['101']);
    expect(codes[0].parentElement).toHaveTextContent(/^Tea101$/);
  });
});
