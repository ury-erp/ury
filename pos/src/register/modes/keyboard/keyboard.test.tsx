import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const h = vi.hoisted(() => ({
  syncOrder: vi.fn(),
  menu: vi.fn(),
  fetch: vi.fn(),
  post: vi.fn(),
  print: vi.fn(),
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
  const value = { availabilityMap: {}, refetchItem: vi.fn() };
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
  useRegisterDialogs.setState({ confirmNew: false, paying: null });
  h.menu.mockResolvedValue([]);
  h.post.mockResolvedValue({});
  h.print.mockResolvedValue('socket');
  usePOSStore.setState({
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
