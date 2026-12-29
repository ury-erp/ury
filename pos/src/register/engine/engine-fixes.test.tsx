// Store and UI mocks are deliberately loose.
/* eslint-disable @typescript-eslint/no-explicit-any, no-restricted-syntax */
import { useLayoutEffect } from 'react';
import { act, render, renderHook, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const h = vi.hoisted(() => ({ fetch: vi.fn(), table: vi.fn(), post: vi.fn(), preview: vi.fn(), success: vi.fn(), error: vi.fn() }));

vi.mock('@ury/core', () => ({
  call: { get: vi.fn(), post: h.post },
  db: {},
  storage: { setItem: vi.fn(), getItem: vi.fn() },
  siteCurrencyCode: () => null,
  currencyDisplaySymbol: () => '',
  formatCurrency: (amount: number) => `Rs ${amount}`,
  parseFrappeError: (err: any, fallback: string) => err?.message || fallback,
  createSendGuard: vi.fn(),
  isServerAnswer: vi.fn(),
  isUserRestrictedFromTableOrders: () => false,
}));
vi.mock('@ury/ui', () => ({
  showToast: { success: h.success, error: h.error },
  Button: ({ children, ...props }: any) => <button {...props}>{children}</button>,
  Input: (props: any) => <input {...props} />,
  Dialog: ({ children }: any) => <div>{children}</div>,
  DialogContent: ({ children }: any) => <div>{children}</div>,
  DialogHeader: ({ children }: any) => <div>{children}</div>,
  DialogTitle: ({ children }: any) => <h2>{children}</h2>,
  ConfirmDialog: () => null,
  cn: (...names: string[]) => names.filter(Boolean).join(' '),
}));
vi.mock('../../store/root-store', () => ({
  useRootStore: Object.assign(
    (select: any) => select({ user: { name: 'u1', roles: [] } }),
    { getState: () => ({ user: { name: 'u1', roles: [] } }) },
  ),
}));
vi.mock('../../lib/menu-api', () => ({
  getRestaurantMenu: vi.fn(async () => []),
  getAggregatorMenu: vi.fn(async () => []),
}));
vi.mock('../../lib/pos-profile-api', () => ({ getCombinedPosProfile: vi.fn(), getCurrencyInfo: vi.fn() }));
vi.mock('../../lib/menu-course-api', () => ({ getMenuCourses: vi.fn(async () => []) }));
vi.mock('../../lib/customer-api', () => ({ getCustomerGroups: vi.fn(), getCustomerTerritories: vi.fn() }));
vi.mock('../../lib/payment-api', () => ({ getPaymentModes: vi.fn(async () => ['Cash', 'Card']) }));
vi.mock('../../lib/order-api', () => ({ getTableOrder: h.table, fetchInvoiceByName: h.fetch }));
vi.mock('../../lib/register-api', () => ({ previewBillDiscount: h.preview, previewOrderTotals: vi.fn() }));
vi.mock('../../lib/print', () => ({
  openCashDrawer: vi.fn(),
  printOrder: vi.fn(),
  openPrintWindow: vi.fn(),
  PrintBlockedError: class extends Error {},
}));
vi.mock('../../i18n', () => ({ t: (key: string) => key }));

import { usePOSStore, type MenuItem, type OrderItem } from '../../store/pos-store';
import { useLineActions } from './useLineActions';
import { useHeldOrders } from './gaps/held-orders';
import { getRestaurantMenu } from '../../lib/menu-api';
import { newBill, useBill } from './useBill';
import { usePayment } from './usePayment';
import { useItemTap } from './useItemTap';
import { MENU_REFETCH_MS, useMenu } from './useMenu';
import { useRegisterDialogs } from './gaps/useRegisterActions';
import { RegisterActions } from './components/RegisterActions';
import type { PayTarget } from './types';

const store = () => usePOSStore.getState();
const line = (id: string, extra: Partial<OrderItem> = {}) =>
  ({ id, item: id, name: id, price: 10, quantity: 1, uniqueId: id, ...extra }) as OrderItem;
const target = (over: Partial<PayTarget> = {}): PayTarget => ({
  invoice: 'INV-1', customer: 'C', table: null, grandTotal: 20, roundedTotal: 20, printed: true, mergedInvoice: null, ...over,
});
const saved = (over: object = {}) => ({
  name: 'INV-1', order_type: 'Take Away', customer: 'C1', docstatus: 0, grand_total: 20, rounded_total: 20,
  items: [], ...over,
}) as never;
const deferred = () => {
  let resolve!: (value: unknown) => void;
  const promise = new Promise((done) => { resolve = done; });
  return { promise, resolve };
};

beforeEach(() => {
  vi.clearAllMocks();
  h.table.mockResolvedValue({ message: null });
  h.fetch.mockResolvedValue({ name: 'INV-1', docstatus: 1 });
  h.post.mockResolvedValue({});
  usePOSStore.setState({
    posProfile: { name: 'P', branch: 'B', company: 'C', edit_order_type: 1, enable_discount: 1, enable_payment_without_printing: 0 } as never,
    paymentModes: ['Cash', 'Card'],
    selectedOrderType: 'Take Away', selectedTable: null, selectedRoom: null, selectedAggregator: null,
    selectedCustomer: null, customerSource: 'auto', activeOrders: [], savedInvoice: null, orderId: null,
    isUpdatingOrder: false, orderLoading: false, menuLoading: false, menuError: null, error: null,
    isPaying: false, isSending: false, lastPayment: null, carryCartToTable: false, noOfPax: 1, orderComment: '',
    menuItems: [],
  });
});
afterEach(() => vi.useRealTimers());

describe('the chosen payment mode', () => {
  const discounted = { discount_amount: 2, net_total: 18, total_taxes: 0, grand_total: 18, rounded_total: 18 };

  it('takes the new amount, with no cash added on top', async () => {
    h.preview.mockResolvedValue(discounted);
    const { result } = renderHook(() => usePayment(target()));
    await act(async () => {});
    act(() => result.current.payWith('Card'));
    act(() => result.current.setDiscountValue('10'));
    await act(async () => result.current.applyDiscount());

    expect(result.current.paymentInputs).toEqual({ Card: '18' });
    expect(result.current.change).toBe(0);
  });

  it('is left alone once typed, and cash never shows a stale amount', async () => {
    h.preview.mockResolvedValue(discounted);
    const seen: Array<[number, string]> = [];
    const { result } = renderHook(() => {
      const payment = usePayment(target());
      useLayoutEffect(() => {
        seen.push([payment.amountDue, payment.paymentInputs.Cash]);
      });
      return payment;
    });
    await act(async () => {});
    act(() => result.current.setDiscountValue('10'));
    await act(async () => result.current.applyDiscount());
    expect(seen.filter(([due, cash]) => cash !== undefined && Number(cash) !== due)).toEqual([]);

    act(() => result.current.setPaymentInput('Card', '5'));
    act(() => result.current.setDiscountValue(''));
    await act(async () => {});
    expect(result.current.paymentInputs).toEqual({ Cash: '18', Card: '5' });
  });

  it('keeps the same list of modes when the server returns it again', async () => {
    const before = store().paymentModes;
    await store().fetchPaymentModes();
    expect(store().paymentModes).toBe(before);
  });
});

describe('while a payment runs', () => {
  it('refuses cart edits and a new order, then keeps the change until the next item', async () => {
    const post = deferred();
    h.post.mockReturnValue(post.promise);
    usePOSStore.setState({ activeOrders: [line('TEA')] });
    const { result } = renderHook(() => usePayment(target()));
    await act(async () => {});
    act(() => result.current.setPaymentInput('Cash', '50'));
    let paying!: Promise<boolean>;
    act(() => { paying = result.current.pay(); });

    expect(store().isPaying).toBe(true);
    await act(() => store().addToOrder(line('CAKE')));
    expect(newBill({ discard: true })).toBe('paying');
    expect(store().activeOrders.map((entry) => entry.id)).toEqual(['TEA']);
    expect(h.error).toHaveBeenCalledWith('errors.payment_in_progress');

    await act(async () => { post.resolve({}); await paying; });
    expect(store().isPaying).toBe(false);
    expect(store().lastPayment).toEqual({ invoice: 'INV-1', change: 30 });
    expect(h.success).toHaveBeenCalledWith('payment.success payment.change_due');

    render(<RegisterActions />);
    expect(screen.getByTestId('last-change')).toBeInTheDocument();
    await act(() => store().addToOrder(line('CAKE')));
    expect(screen.queryByTestId('last-change')).not.toBeInTheDocument();
  });

  it('toasts a failure, and leaving the screen closes the pay dialog for good', async () => {
    h.post.mockRejectedValue(new Error('refused'));
    const { result } = renderHook(() => usePayment(target()));
    await act(async () => {});
    await act(() => result.current.pay());
    expect(h.error).toHaveBeenCalledWith('refused');
    expect(store().isPaying).toBe(false);

    useRegisterDialogs.setState({ paying: 'INV-1' });
    const view = render(<RegisterActions />);
    view.unmount();
    expect(useRegisterDialogs.getState().paying).toBeNull();
  });

  it('clears an old error when the discount is cleared, so the bill can be paid', async () => {
    h.preview.mockImplementation(async (_name, _type, value) => {
      if (value) throw new Error('no');
      return { discount_amount: 0, net_total: 20, total_taxes: 0, grand_total: 20, rounded_total: 20 };
    });
    const stored = target({ grandTotal: 18, roundedTotal: 18, discountPercentage: 10, discountAmount: 2 });
    const { result } = renderHook(() => usePayment(stored));
    await act(async () => {});
    act(() => result.current.setDiscountValue('20'));
    await act(async () => result.current.applyDiscount());
    expect(result.current.error).toBe('no');
    expect(result.current.canPay).toBe(false);

    await act(async () => result.current.setDiscountValue(''));
    expect(result.current.error).toBeNull();
    expect(result.current.canPay).toBe(true);
  });
});

describe('a late table order', () => {
  const bill = { name: 'INV-T', order_type: 'Dine In', docstatus: 0, items: [{ name: 'r', item_code: 'SOUP', item_name: 'Soup', qty: 1, rate: 5 }] };

  it.each([
    ['a new order', () => store().resetOrderState()],
    ['a cleared table', () => store().clearTableOrder()],
    ['another order type', () => store().setSelectedOrderType('Delivery')],
  ])('does not overwrite %s', async (_name, change) => {
    const answer = deferred();
    h.table.mockReturnValue(answer.promise);
    usePOSStore.setState({ selectedOrderType: 'Dine In', selectedTable: 'T1' });
    const loading = store().loadTableOrder('T1');
    change();
    await store().addToOrder(line('TEA'));
    answer.resolve({ message: bill });
    await loading;

    expect(store().activeOrders.map((entry) => entry.id)).toEqual(['TEA']);
    expect(store().orderLoading).toBe(false);
  });

  it('still loads when the type is set to the order\'s own right after the table', async () => {
    const answer = deferred();
    h.table.mockReturnValue(answer.promise);
    const loading = store().loadTableOrder('T1');
    store().setSelectedOrderType('Dine In');
    answer.resolve({ message: bill });
    await loading;
    expect(store().orderId).toBe('INV-T');
  });

  it('keeps customer, pax and note of a cart moved to an empty table', async () => {
    usePOSStore.setState({
      selectedOrderType: 'Dine In', carryCartToTable: true, activeOrders: [line('TEA')],
      selectedCustomer: { id: 'C9', name: 'Nine', phone: '' }, customerSource: 'manual',
      noOfPax: 4, orderComment: 'no nuts',
    });
    await store().loadTableOrder('T2');
    expect(store()).toMatchObject({ noOfPax: 4, orderComment: 'no nuts', customerSource: 'manual' });
    expect(store().selectedCustomer?.id).toBe('C9');
  });
});

describe('guests on a free table', () => {
  it('starts at 1 when the server sends the text "0"', async () => {
    h.table.mockResolvedValue({ message: { name: null, items: [], no_of_pax: '0' } });
    act(() => usePOSStore.setState({ selectedOrderType: 'Dine In', activeOrders: [] }));
    await act(() => store().loadTableOrder('T1'));
    expect(store().noOfPax).toBe(1);
  });
});

describe('merged bill total', () => {
  it('includes this bill when rounding is off', () => {
    usePOSStore.setState({ posProfile: { name: 'P', disable_rounded_total: 1 } as never });
    store().loadSavedInvoice(saved({ grand_total: 20.5, rounded_total: 0, custom_merged_pos_invoice: 'INV-2', custom_merged_total: 10 }));
    expect(renderHook(() => useBill()).result.current.total).toBe(30.5);
  });
});

describe('menu refresh and taps', () => {
  const row = { item: 'TEA', item_name: 'Tea', item_image: null, rate: 10, course: 'Drinks' };
  const item = { id: 'TEA', item: 'TEA', name: 'Tea', price: 10 } as MenuItem;
  const tapMenu = { isUnavailable: () => false, unavailableReason: () => null, headroom: () => undefined };

  it('refreshes in the background, also after an unrelated error', async () => {
    vi.useFakeTimers();
    vi.mocked(getRestaurantMenu).mockResolvedValue([row] as never);
    renderHook(() => useMenu());
    await act(() => vi.advanceTimersByTimeAsync(0));
    const answer = deferred();
    vi.mocked(getRestaurantMenu).mockReturnValue(answer.promise as never);
    usePOSStore.setState({ error: 'Failed to load table order' });
    await act(() => vi.advanceTimersByTimeAsync(MENU_REFETCH_MS));

    expect(getRestaurantMenu).toHaveBeenCalledTimes(2);
    expect(store().menuLoading).toBe(false);
    await act(async () => answer.resolve([{ ...row, rate: 12 }]));
    expect(store().menuItems[0].price).toBe(12);
    expect(store().error).toBe('Failed to load table order');
  });

  it('says why a tap is refused', () => {
    usePOSStore.setState({ menuLoading: true });
    const { result } = renderHook(() => useItemTap(tapMenu));
    expect(result.current.add(item)).toBe(false);
    expect(h.error).toHaveBeenCalledWith('errors.menu_loading');
  });
});

describe('re-check regressions', () => {
  const tea = { item: 'TEA', item_name: 'Tea', item_image: null, rate: 10, course: 'Drinks' };

  it('does not reduce a printed row on the server while a payment runs', () => {
    const run = vi.fn();
    const reduce = { reduceQty: { allowed: true, run }, reducingItemKey: null };
    const row = line('TEA', { quantity: 2, invoiceItemName: 'row' });
    usePOSStore.setState({ isPaying: true });
    const { result } = renderHook(() => useLineActions({ reduce }));

    act(() => result.current.dec(row));
    expect(result.current.disabled).toBe(true);
    expect(run).not.toHaveBeenCalled();
    expect(h.error).toHaveBeenCalledWith('errors.payment_in_progress');
  });

  it('keeps the order of a take-away table saved as Dine In (captain screen)', async () => {
    const answer = deferred();
    h.table.mockReturnValue(answer.promise);
    usePOSStore.setState({ selectedOrderType: 'Dine In' });
    store().setSelectedTable('TA1', 'Hall');
    store().setSelectedOrderType('Take Away');
    await act(async () => answer.resolve({
      message: { name: 'INV-T', order_type: 'Dine In', docstatus: 0, items: [{ name: 'r', item_code: 'SOUP', item_name: 'Soup', qty: 1, rate: 5 }] },
    }));
    expect(store().orderId).toBe('INV-T');
    expect(store().activeOrders).toHaveLength(1);
  });

  it('drops the change of the last payment when another bill is opened', () => {
    usePOSStore.setState({ lastPayment: { invoice: 'INV-0', change: 30 } });
    store().loadSavedInvoice(saved());
    expect(store().lastPayment).toBeNull();
  });

  it('puts the amount back on the chosen mode after the due passed through 0', async () => {
    const { result, rerender } = renderHook(
      (loyaltyAmount: number) => usePayment(target(), { loyaltyPoints: loyaltyAmount, loyaltyAmount }),
      { initialProps: 0 },
    );
    await act(async () => {});
    act(() => result.current.payWith('Card'));
    rerender(20);
    rerender(0);
    expect(result.current.paymentInputs).toEqual({ Card: '20' });
  });

  it('pays a fully discounted bill with one zero row and no change', async () => {
    const zero = { discount_amount: 20, net_total: 0, total_taxes: 0, grand_total: 0, rounded_total: 0 };
    h.preview.mockResolvedValue(zero);
    const { result } = renderHook(() => usePayment(target()));
    await act(async () => {});
    act(() => result.current.setDiscountValue('100'));
    await act(async () => result.current.applyDiscount());

    expect(result.current.change).toBe(0);
    expect(result.current.canPay).toBe(true);
    await act(() => result.current.pay());
    expect(h.post.mock.calls[0][1].payments).toEqual([{ mode_of_payment: 'Cash', amount: 0 }]);
  });

  it('ignores a menu refresh that started before the order type changed', async () => {
    const stale = deferred();
    vi.mocked(getRestaurantMenu).mockResolvedValue([{ ...tea, rate: 20 }] as never);
    usePOSStore.setState({ activeOrders: [line('CAKE')], menuItems: [{ id: 'CAKE', item: 'CAKE', name: 'CAKE', price: 10 } as MenuItem] });
    const change = await store().switchOrderTypeKeepingCart('Delivery');
    vi.mocked(getRestaurantMenu).mockReturnValue(stale.promise as never);
    const refresh = store().fetchMenuItems({ background: true });
    act(() => { change.confirm(); });
    await act(async () => { stale.resolve([tea]); await refresh; });
    expect(store().menuItems[0].price).toBe(20);
  });

  it('refuses to open a bill that answers after a payment has started', async () => {
    const answer = deferred();
    h.fetch.mockReturnValue(answer.promise);
    const opening = renderHook(() => useBill()).result.current.openBill('INV-B');
    usePOSStore.setState({ isPaying: true });
    answer.resolve({ name: 'INV-B', docstatus: 0, items: [] });
    await expect(opening).resolves.toBe('failed');
    expect(store().savedInvoice).toBeNull();
  });

  it('keeps refreshing the menu after a failed type switch', async () => {
    vi.mocked(getRestaurantMenu).mockRejectedValueOnce(new Error('offline'));
    await store().switchOrderTypeKeepingCart('Delivery');
    expect(store().menuError).toBeNull();
  });

  it('keeps a held order whose table load was overtaken', async () => {
    const answer = deferred();
    h.table.mockReturnValue(answer.promise);
    vi.mocked(getRestaurantMenu).mockResolvedValue([tea] as never);
    usePOSStore.setState({ selectedOrderType: 'Dine In', selectedTable: 'T1', selectedRoom: 'Hall', activeOrders: [line('TEA')] });
    const { result } = renderHook(() => useHeldOrders());
    act(() => { result.current.hold(); });
    const id = result.current.orders[0].id;

    let retrieving!: ReturnType<typeof result.current.retrieve>;
    await act(async () => { retrieving = result.current.retrieve(id); });
    act(() => { newBill({ discard: true }); });
    await act(async () => { answer.resolve({ message: null }); });
    expect((await retrieving).status).toBe('failed');
    expect(result.current.orders).toHaveLength(1);
  });
});
