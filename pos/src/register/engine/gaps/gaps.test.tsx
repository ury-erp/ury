import { act, fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const h = vi.hoisted(() => ({
  syncOrder: vi.fn(),
  tableOrder: vi.fn(),
  menu: vi.fn(),
  riders: vi.fn(),
  setRider: vi.fn(),
  loyalty: vi.fn(),
}));

vi.mock('../../../i18n', () => ({
  t: (key: string, params?: Record<string, unknown>) =>
    (params?.number !== undefined ? `Seat ${params.number}` : key),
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
  getTableOrder: h.tableOrder,
  fetchInvoiceByName: vi.fn(),
  orderCommentForSync: (comment: string) => comment,
}));
vi.mock('../../../lib/register-api', () => ({
  getDeliveryRiders: h.riders,
  setDeliveryRider: h.setRider,
  getLoyaltyInfo: h.loyalty,
  previewBillDiscount: vi.fn(),
}));
vi.mock('../../../lib/kot-status-api', () => ({ getOrderKotStatus: vi.fn().mockResolvedValue({ items: {} }) }));
vi.mock('../../../components/ProductDialog', () => ({ default: () => null }));

import type { POSInvoice } from '../../../lib/order-api';
import { isCartDirty, setFireLater, usePOSStore, type OrderItem } from '../../../store/pos-store';
import { BillLines } from '../components/BillLines';
import { RegisterActions } from '../components/RegisterActions';
import { useBill } from '../useBill';
import { useSendOrder } from '../useSendOrder';
import { useFireLater } from './fire-later';
import { MAX_HELD, useHeldOrders } from './held-orders';
import { LoyaltyRedeem } from './LoyaltyRedeem';
import { RiderSelect } from './RiderSelect';
import { seatOf, toggleSeat } from './seat-note';
import { useRegisterActions, useRegisterDialogs } from './useRegisterActions';

const store = () => usePOSStore.getState();
const line = (over: Partial<OrderItem> = {}) =>
  ({ id: 'tea', item: 'tea', name: 'Tea', price: 5, quantity: 1, uniqueId: 'a', reservationLineKey: 'a', ...over }) as OrderItem;
const cake = () => line({ id: 'cake', item: 'cake', name: 'Cake', price: 8, uniqueId: 'b', reservationLineKey: 'b' });
const menuItem = (item: string, rate: number) => ({ item, item_name: item, rate, course: 'c' });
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

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  useFireLater.setState({ byInvoice: {} });
  useRegisterDialogs.setState({ confirmNew: false, paying: null });
  h.menu.mockResolvedValue([menuItem('tea', 5), menuItem('cake', 8)]);
  h.tableOrder.mockResolvedValue({ message: null });
  usePOSStore.setState({
    posProfile: { name: 'P', branch: 'B', company: 'Co' } as never,
    selectedOrderType: 'Take Away',
    selectedTable: null,
    selectedRoom: null,
    selectedAggregator: null,
    selectedCustomer: { id: 'C1', name: 'Cust', phone: '1' },
    isUpdatingOrder: false,
    orderId: null,
    originalOrderType: null,
    savedInvoice: null,
    activeOrders: [line()],
    orderComment: '',
    noOfPax: 1,
    lastModifiedTime: null,
    orderLoading: false,
    isSending: false,
  });
});

const send = async (keepOpen = false) => {
  const { result } = renderHook(() => useSendOrder());
  let outcome: { ok: boolean } | undefined;
  await act(async () => { outcome = await result.current.send({ keepOpen }); });
  return outcome;
};

describe('fire later', () => {
  it('holds the line back from the send and brings it back with the bill', async () => {
    usePOSStore.setState({ activeOrders: [line(), cake()] });
    act(() => setFireLater('b', true));
    h.syncOrder.mockResolvedValue({ message: invoice() });
    await send();

    expect(h.syncOrder.mock.calls[0][0].items.map((i: { item: string }) => i.item)).toEqual(['tea']);
    expect(store().activeOrders).toHaveLength(0);

    act(() => store().loadSavedInvoice(invoice()));
    expect(store().activeOrders.map(l => [l.id, Boolean(l.fireLater)])).toEqual([['tea', false], ['cake', true]]);
    expect(isCartDirty(store())).toBe(false);
    expect(renderHook(() => useBill()).result.current.payBlocked).toBe('later');

    await act(async () => { await store().removeFromOrder('b'); });
    expect(useFireLater.getState().byInvoice['INV-1']).toBeUndefined();
  });

  it('refuses a send when every line is later', async () => {
    act(() => setFireLater('a', true));
    await expect(send()).resolves.toEqual({ ok: false });
    expect(h.syncOrder).not.toHaveBeenCalled();
  });

  it('does not add a new tap to a held line, and only marks unsent lines', async () => {
    act(() => setFireLater('a', true));
    await act(async () => { await store().addToOrder(line({ uniqueId: undefined, reservationLineKey: undefined })); });
    expect(store().activeOrders.map(l => l.quantity)).toEqual([1, 1]);

    usePOSStore.setState({ activeOrders: [line({ invoiceItemName: 'r1' })] });
    act(() => setFireLater('a', true));
    expect(store().activeOrders[0].fireLater).toBeUndefined();
  });

  it('marks and fires from the line', () => {
    render(<BillLines />);
    fireEvent.click(screen.getByRole('button', { name: 'register_extras.fire_later' }));
    expect(store().activeOrders[0].fireLater).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: 'register_extras.fire_now' }));
    expect(store().activeOrders[0].fireLater).toBe(false);
  });
});

describe('seat note', () => {
  it('sets, replaces and clears the seat and keeps the rest', () => {
    expect(toggleSeat('no ice', 2)).toBe('Seat 2, no ice');
    expect(toggleSeat('Seat 2, no ice', 3)).toBe('Seat 3, no ice');
    expect(toggleSeat('Seat 3, no ice', 3)).toBe('no ice');
    expect(seatOf('Seat 12')).toBe(12);
  });

  it('offers at least four seats and writes through the line note', () => {
    render(<BillLines />);
    fireEvent.click(screen.getByRole('button', { name: 'bill_lines.note' }));
    expect(screen.getByRole('button', { name: 'Seat 4' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Seat 5' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Seat 2' }));
    fireEvent.click(screen.getByRole('button', { name: 'comment.save_button' }));
    expect(store().activeOrders[0].comment).toBe('Seat 2');
  });
});

describe('held orders', () => {
  const held = () => renderHook(() => useHeldOrders());

  it('parks an unsent order and retrieves it at today prices, saying what changed', async () => {
    usePOSStore.setState({ activeOrders: [line(), cake()], noOfPax: 3 });
    const hook = held();
    act(() => { expect(hook.result.current.hold()).toBe('held'); });
    expect(store().activeOrders).toHaveLength(0);
    expect(hook.result.current.orders).toHaveLength(1);

    h.menu.mockResolvedValue([menuItem('tea', 6)]);
    let outcome;
    await act(async () => { outcome = await hook.result.current.retrieve(hook.result.current.orders[0].id); });
    expect(outcome).toMatchObject({ status: 'ok', removed: ['Cake'], repriced: [{ name: 'Tea', from: 5, to: 6 }] });
    expect(store().activeOrders.map(l => l.price)).toEqual([6]);
    expect(store().noOfPax).toBe(3);
    expect(hook.result.current.orders).toHaveLength(0);
  });

  it('asks before replacing unsent lines, and keeps an order nothing of which is sold', async () => {
    const hook = held();
    act(() => { hook.result.current.hold(); });
    const id = hook.result.current.orders[0].id;
    usePOSStore.setState({ activeOrders: [cake()] });
    await act(async () => {
      await expect(hook.result.current.retrieve(id)).resolves.toMatchObject({ status: 'dirty' });
    });
    expect(store().activeOrders[0].id).toBe('cake');

    h.menu.mockResolvedValue([]);
    await act(async () => {
      await expect(hook.result.current.retrieve(id, { discard: true })).resolves.toMatchObject({ status: 'unavailable' });
    });
    expect(hook.result.current.orders).toHaveLength(1);
  });

  it('stops at the limit and is not offered for a saved bill', () => {
    const hook = held();
    for (let i = 0; i < MAX_HELD; i++) {
      usePOSStore.setState({ activeOrders: [line()] });
      act(() => { hook.result.current.hold(); });
    }
    act(() => usePOSStore.setState({ activeOrders: [line()] }));
    act(() => { expect(hook.result.current.hold()).toBe('full'); });
    expect(store().activeOrders).toHaveLength(1);

    act(() => store().loadSavedInvoice(invoice()));
    expect(hook.result.current.canHold).toBe(false);
  });
});

describe('RiderSelect', () => {
  it('shows only for a saved Delivery bill', async () => {
    h.riders.mockResolvedValue([{ name: 'r@x', full_name: 'Ray' }]);
    const { container, unmount } = render(<RiderSelect />);
    expect(container).toBeEmptyDOMElement();
    unmount();

    act(() => store().loadSavedInvoice(invoice({ order_type: 'Delivery' })));
    render(<RiderSelect />);
    await waitFor(() => expect(screen.getByRole('combobox')).toBeInTheDocument());
  });
});

describe('LoyaltyRedeem', () => {
  const info = { loyalty_program: 'L', points: 500, conversion_factor: 0.5, max_redeemable_points: 100, max_redeemable_amount: 50 };

  it('caps the points at what the bill takes and reports their value', async () => {
    h.loyalty.mockResolvedValue(info);
    const onChange = vi.fn();
    const { rerender } = render(<LoyaltyRedeem customer="C1" total={50} onChange={onChange} />);
    fireEvent.change(await screen.findByRole('spinbutton'), { target: { value: '999' } });
    expect(onChange).toHaveBeenLastCalledWith({ points: 100, amount: 50 });

    rerender(<LoyaltyRedeem customer="C1" total={20} onChange={onChange} />);
    expect(onChange).toHaveBeenLastCalledWith({ points: 40, amount: 20 });
  });

  it('stays hidden without a programme and on merged bills', async () => {
    h.loyalty.mockResolvedValue({ ...info, loyalty_program: null, points: 0 });
    const first = render(<LoyaltyRedeem customer="C1" total={50} onChange={vi.fn()} />);
    await waitFor(() => expect(h.loyalty).toHaveBeenCalled());
    expect(first.container).toBeEmptyDOMElement();

    h.loyalty.mockClear();
    const second = render(<LoyaltyRedeem customer="C1" total={50} merged onChange={vi.fn()} />);
    expect(second.container).toBeEmptyDOMElement();
    expect(h.loyalty).not.toHaveBeenCalled();
  });
});

describe('RegisterActions', () => {
  it('sends unsent changes before paying', async () => {
    h.syncOrder.mockResolvedValue({ message: invoice() });
    const onPay = vi.fn();
    render(<RegisterActions onPay={onPay} />);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'payment.print_and_pay' })); });

    expect(h.syncOrder).toHaveBeenCalledTimes(1);
    expect(onPay).toHaveBeenCalledWith(expect.objectContaining({ invoice: 'INV-1' }));
    expect(store().orderId).toBe('INV-1');
  });

  it('does not send or pay while a line is held back', async () => {
    usePOSStore.setState({ activeOrders: [line(), cake()] });
    act(() => setFireLater('b', true));
    const onPay = vi.fn();
    const { result } = renderHook(() => useRegisterActions({ onPay }));
    expect(result.current.canPay).toBe(false);
    expect(result.current.payBlockedReason).toBe('register_extras.pay_later');
    await act(async () => { await result.current.pay(); });
    expect(h.syncOrder).not.toHaveBeenCalled();
    expect(onPay).not.toHaveBeenCalled();
  });

  it('asks before a hotkey drops unsent lines', () => {
    render(<RegisterActions />);
    const { result } = renderHook(() => useRegisterActions());
    act(() => result.current.newOrder());
    expect(screen.getByText('register_extras.discard_title')).toBeInTheDocument();
    expect(store().activeOrders).toHaveLength(1);
    fireEvent.click(screen.getByRole('button', { name: 'register_extras.discard_confirm' }));
    expect(store().activeOrders).toHaveLength(0);
  });
});
