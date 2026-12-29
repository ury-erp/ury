import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';

// Only the network layer is mocked; the engine, store and components are real.
const h = vi.hoisted(() => ({
  syncOrder: vi.fn(),
  getTableOrder: vi.fn(),
  fetchInvoiceByName: vi.fn(),
  post: vi.fn(),
  printOrder: vi.fn(),
  tables: vi.fn(),
  menu: vi.fn(),
  tableBills: vi.fn(),
  openBills: vi.fn(),
  availability: vi.fn(),
}));

vi.mock('../../../i18n', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../../i18n')>()),
  t: (key: string) => key,
}));
vi.mock('@ury/core', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@ury/core')>()),
  call: { get: vi.fn(async () => ({ message: {} })), post: h.post },
  subscribeTableOccupancy: () => () => {},
}));
vi.mock('../../../lib/order-api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../../lib/order-api')>()),
  syncOrder: h.syncOrder,
  getTableOrder: h.getTableOrder,
  fetchInvoiceByName: h.fetchInvoiceByName,
}));
vi.mock('../../../lib/table-api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../../lib/table-api')>()),
  getRooms: vi.fn(async () => [{ name: 'Hall', branch: 'B' }]),
  getTableCount: vi.fn(async () => 2),
  getTables: h.tables,
  getActiveReservations: vi.fn(async () => []),
  getBranchReservationSettings: vi.fn(async () => null),
  checkTableReservation: vi.fn(async () => null),
}));
vi.mock('../../../lib/invoice-api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../../lib/invoice-api')>()),
  getOpenBillsForTable: h.tableBills,
  getPOSInvoices: h.openBills,
  getSplitGroup: vi.fn(async () => ({ invoices: [] })),
  getPOSInvoiceItems: vi.fn(async () => ({ items: [] })),
}));
vi.mock('../../../lib/menu-api', () => ({ getRestaurantMenu: h.menu, getAggregatorMenu: vi.fn(async () => []) }));
vi.mock('../../../lib/payment-api', () => ({ getPaymentModes: vi.fn(async () => ['Cash']) }));
vi.mock('../../../lib/menu-course-api', () => ({ getMenuCourses: vi.fn(async () => []) }));
vi.mock('../../../lib/availability-api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../../lib/availability-api')>()),
  getItemAvailability: h.availability,
}));
vi.mock('../../../lib/register-api', () => ({
  previewOrderTotals: vi.fn(async () => ({ net_total: 10, taxes: [], total_taxes: 0, grand_total: 10, rounded_total: 10 })),
  previewBillDiscount: vi.fn(),
  getDeliveryRiders: vi.fn(async () => []),
  setDeliveryRider: vi.fn(),
  getLoyaltyInfo: vi.fn(async () => null),
}));
vi.mock('../../../lib/print', () => ({
  printOrder: h.printOrder,
  openPrintWindow: vi.fn(() => ({ close: vi.fn() })),
  openCashDrawer: vi.fn(),
  PrintBlockedError: class extends Error {},
}));
vi.mock('../../../lib/kot-status-api', () => ({ getOrderKotStatus: vi.fn(async () => ({ items: {} })) }));
vi.mock('../../../components/CustomerPicker', () => ({ CustomerPicker: () => null }));
vi.mock('../../../components/ProductDialog', () => ({ default: () => null }));

import { usePOSStore } from '../../../store/pos-store';
import { useRootStore } from '../../../store/root-store';
import FloorMode from './index';

const TEA = { id: 'TEA', item: 'TEA', name: 'Tea', price: 10, image: null, course: 'Drinks' };
const MENU_ROW = { item: 'TEA', item_name: 'Tea', rate: 10, course: 'Drinks' };
const table = (name: string, occupied: number) => ({
  name, occupied, latest_invoice_time: occupied ? '10:00:00' : null, is_take_away: 0,
  restaurant_room: 'Hall', table_shape: 'Square', layout_x: occupied ? 300 : 10, layout_y: 10,
});
const invoice = (over: Record<string, unknown> = {}) => ({
  name: 'INV-1', order_type: 'Dine In', customer: 'C1', customer_name: 'Guest', mobile_number: '',
  no_of_pax: 1, modified: '2026-01-01 10:00:00', invoice_printed: 0, docstatus: 0, status: 'Draft',
  restaurant_table: 'T1', custom_restaurant_room: 'Hall', net_total: 10, grand_total: 10, rounded_total: 10,
  items: [{ name: 'r1', item_code: 'TEA', item_name: 'Tea', qty: 1, rate: 10, comment: '', reservation_line_key: 'K1' }],
  ...over,
});

const renderMode = async () => {
  render(<MemoryRouter><FloorMode /></MemoryRouter>);
  await screen.findByTestId('table-T1');
};
const click = (name: string | RegExp) => fireEvent.click(screen.getByRole('button', { name }));
const lines = () => usePOSStore.getState().activeOrders;

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
  Object.values(h).forEach((mock) => mock.mockReset());
  h.tables.mockResolvedValue([table('T1', 0), table('T2', 1)]);
  h.menu.mockResolvedValue([MENU_ROW]);
  h.getTableOrder.mockResolvedValue({ message: null });
  h.syncOrder.mockResolvedValue({ message: invoice() });
  h.fetchInvoiceByName.mockResolvedValue(invoice());
  h.post.mockResolvedValue({ message: {} });
  h.printOrder.mockResolvedValue(undefined);
  h.tableBills.mockResolvedValue([]);
  h.openBills.mockResolvedValue({ invoices: [], hasMore: false });
  h.availability.mockResolvedValue({ sellable: true, available_qty: null });
  useRootStore.setState({ user: { name: 'Administrator', full_name: 'A', roles: ['URY Manager'] } as never });
  usePOSStore.getState().resetOrderState();
  usePOSStore.setState({
    posProfile: {
      name: 'P', branch: 'B', company: 'Co', print_format: 'F', cashier: 'Administrator', owner: 'Administrator',
      paymentModes: ['Cash'], enable_discount: 0, default_customer: 'C1',
    } as never,
    paymentModes: ['Cash'],
    menuItems: [TEA] as never,
    selectedCustomer: { id: 'C1', name: 'Guest', phone: '' },
  });
});

const addTeaToT1 = async () => {
  await renderMode();
  fireEvent.click(screen.getByTestId('table-T1'));
  const tile = await screen.findByRole('button', { name: /Tea/ });
  await waitFor(() => expect(usePOSStore.getState().orderLoading).toBe(false));
  await waitFor(() => expect(usePOSStore.getState().menuLoading).toBe(false));
  act(() => usePOSStore.getState().setSelectedCustomer({ id: 'C1', name: 'Guest', phone: '' }));
  fireEvent.click(tile);
  expect(lines()).toHaveLength(1);
};

describe('FloorMode', () => {
  it('opens a free table with its menu, adds an item, changes the quantity and goes back', async () => {
    await addTeaToT1();
    click('bill_lines.increase');
    expect(lines()[0].quantity).toBe(2);
    click('floor.back_to_tables');
    expect(screen.getByTestId('table-T1')).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByTestId('floor-layout')).toBeInTheDocument();
  });

  it('asks before another table replaces unsent items', async () => {
    await addTeaToT1();
    click('floor.back_to_tables');
    fireEvent.click(screen.getByTestId('table-T2'));
    expect(screen.getByText('register_extras.discard_title')).toBeInTheDocument();
    expect(usePOSStore.getState().selectedTable).toBe('T1');
  });

  it('sends the order and keeps the bill beside the plan', async () => {
    await addTeaToT1();
    click('register_extras.send');
    await waitFor(() => expect(usePOSStore.getState().savedInvoice?.name).toBe('INV-1'));
    expect(h.syncOrder).toHaveBeenCalledWith(expect.objectContaining({ table: 'T1', order_type: 'Dine In' }));
    expect(screen.getByTestId('bill-line')).toBeInTheDocument();
  });

  it('pays: sends first, then opens the pay panel', async () => {
    usePOSStore.setState((s) => ({ posProfile: { ...s.posProfile!, enable_payment_without_printing: 1 } as never }));
    await addTeaToT1();
    click('payment.pay');
    const panel = await screen.findByRole('dialog');
    expect(h.syncOrder).toHaveBeenCalledTimes(1);
    fireEvent.change(within(panel).getByRole('spinbutton', { name: 'Cash' }), { target: { value: '10' } });
    fireEvent.click(within(panel).getByTestId('pay-button'));
    await waitFor(() => expect(h.post).toHaveBeenCalled());
  });

  it('offers print and pay when the profile requires printing', async () => {
    await addTeaToT1();
    click('payment.print_and_pay');
    const panel = await screen.findByRole('dialog');
    fireEvent.change(within(panel).getByRole('spinbutton', { name: 'Cash' }), { target: { value: '10' } });
    fireEvent.click(within(panel).getByTestId('pay-button'));
    await waitFor(() => expect(h.printOrder).toHaveBeenCalled());
  });

  it('locks a merged bill', async () => {
    h.getTableOrder.mockResolvedValue({ message: invoice({ custom_merged_pos_invoice: 'INV-2', custom_merged_total: 25 }) });
    await renderMode();
    fireEvent.click(screen.getByTestId('table-T2'));
    expect(await screen.findByText('errors.merged_bill_locked')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'bill_lines.increase' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'floor.add_items' })).toBeDisabled();
  });

  it('starts a counter order without a table', async () => {
    await renderMode();
    click('floor.counter_order');
    expect(usePOSStore.getState().selectedOrderType).toBe('Take Away');
    expect(screen.getByRole('button', { name: 'floor.back_to_tables' })).toBeInTheDocument();
  });

  it('lists table actions with the reason when unavailable', async () => {
    await renderMode();
    click('tables.table_actions');
    fireEvent.click(screen.getByTestId('table-T1'));
    const dialog = screen.getByRole('dialog');
    expect(within(dialog).getByRole('button', { name: /order.print/ })).toBeDisabled();
    expect(within(dialog).getByRole('button', { name: /tables.merge_tables/ })).toBeEnabled();
    expect(within(dialog).getByRole('button', { name: /tables.reserve_table/ })).toHaveTextContent('floor.reservations_off');
  });

  const printed = (over: Record<string, unknown> = {}) =>
    invoice({ invoice_printed: 1, restaurant_table: 'T2', ...over });

  it('opens the bill of a printed table and allows payment', async () => {
    h.tableBills.mockResolvedValue([printed()]);
    h.fetchInvoiceByName.mockResolvedValue(printed());
    await renderMode();
    fireEvent.click(screen.getByTestId('table-T2'));
    await waitFor(() => expect(usePOSStore.getState().savedInvoice?.name).toBe('INV-1'));
    expect(h.tableBills).toHaveBeenCalledWith('T2');
    click('payment.pay');
    expect(await screen.findByRole('dialog')).toBeInTheDocument();
    expect(h.syncOrder).not.toHaveBeenCalled();
  });

  it('asks which bill when a table has several', async () => {
    h.tableBills.mockResolvedValue([printed(), printed({ name: 'INV-2' })]);
    h.fetchInvoiceByName.mockResolvedValue(printed({ name: 'INV-2' }));
    await renderMode();
    fireEvent.click(screen.getByTestId('table-T2'));
    fireEvent.click(await screen.findByTestId('bill-INV-2'));
    await waitFor(() => expect(usePOSStore.getState().savedInvoice?.name).toBe('INV-2'));
    expect(h.fetchInvoiceByName).toHaveBeenCalledWith('INV-2');
  });

  it('lists open counter bills, not table bills, while no bill is open', async () => {
    const counter = printed({ name: 'INV-9', restaurant_table: null, order_type: 'Take Away' });
    h.openBills.mockResolvedValue({ invoices: [counter, printed()], hasMore: false });
    h.fetchInvoiceByName.mockResolvedValue(counter);
    await renderMode();
    const row = await screen.findByTestId('bill-INV-9');
    expect(screen.queryByTestId('bill-INV-1')).not.toBeInTheDocument();
    fireEvent.click(row);
    await waitFor(() => expect(usePOSStore.getState().savedInvoice?.name).toBe('INV-9'));
  });

  it('shows the related bills of a split bill', async () => {
    const split = printed({ custom_split_group: 'G1' });
    h.tableBills.mockResolvedValue([split]);
    h.fetchInvoiceByName.mockResolvedValue(split);
    await renderMode();
    fireEvent.click(screen.getByTestId('table-T2'));
    expect(await screen.findByTestId('related-bills')).toBeInTheDocument();
  });

  it('does not let the screen be left during a payment', async () => {
    await addTeaToT1();
    act(() => usePOSStore.setState({ isPaying: true }));
    expect(screen.getByRole('button', { name: 'floor.back_to_tables' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'floor.close_bill' })).toBeDisabled();
    act(() => usePOSStore.setState({ isPaying: false }));
    click('floor.back_to_tables');
    act(() => usePOSStore.setState({ isPaying: true }));
    expect(screen.getByTestId('table-T2')).toBeDisabled();
    expect(screen.getByRole('button', { name: 'floor.counter_order' })).toBeDisabled();
    act(() => usePOSStore.setState({ isPaying: false }));
  });

  it('lists sold-out items after the others', async () => {
    h.menu.mockResolvedValue([{ ...MENU_ROW, item: 'ALE', item_name: 'Ale' }, MENU_ROW]);
    h.availability.mockImplementation(async ({ item_code }: { item_code: string }) =>
      ({ sellable: item_code !== 'ALE', available_qty: null }));
    await renderMode();
    click('floor.counter_order');
    await waitFor(() => {
      const names = screen.getAllByRole('button', { name: /Tea|Ale/ }).map(node => node.textContent);
      expect(names[0]).toContain('Tea');
      expect(names[1]).toContain('Ale');
    });
  });

  it('gives a room with few tables large cards and wraps long names', async () => {
    const plain = (name: string) => ({ ...table(name, 0), layout_x: undefined, layout_y: undefined });
    h.tables.mockResolvedValue([plain('T1'), plain('Waiting Table Long Name')]);
    await renderMode();
    const card = screen.getByTestId('table-Waiting Table Long Name');
    expect(card.parentElement?.parentElement?.className).toContain('14rem');
    expect(within(card).getByText('Waiting Table Long Name').className).not.toContain('truncate');
  });
});

describe('FloorMode payment and lookup', () => {
  it('has one pay button while the pay panel is open', async () => {
    await addTeaToT1();
    click('payment.print_and_pay');
    const panel = await screen.findByRole('dialog');
    expect(screen.getAllByRole('button', { name: 'payment.print_and_pay' })).toEqual([within(panel).getByTestId('pay-button')]);
    expect(screen.getByRole('button', { name: 'register.back_to_order' })).toBeInTheDocument();
  });

  it('keeps lines changed while another table is looked up', async () => {
    await addTeaToT1();
    click('register_extras.send');
    await waitFor(() => expect(usePOSStore.getState().savedInvoice?.name).toBe('INV-1'));
    await waitFor(() => expect(usePOSStore.getState().isSending).toBe(false));
    click('floor.back_to_tables');
    let answer: (bills: unknown[]) => void = () => {};
    h.tableBills.mockImplementation(() => new Promise((resolve) => { answer = resolve; }));
    fireEvent.click(screen.getByTestId('table-T2'));
    click('bill_lines.increase');
    await act(async () => answer([]));
    expect(usePOSStore.getState().selectedTable).toBe('T1');
    expect(lines()[0].quantity).toBe(2);
  });
});

describe('FloorMode details folding', () => {
  it('folds the details of a counter bill once it is sent', async () => {
    h.syncOrder.mockResolvedValue({ message: invoice({ order_type: 'Take Away', restaurant_table: null }) });
    await renderMode();
    click('floor.counter_order');
    const toggle = screen.getByRole('button', { name: 'floor.details' });
    fireEvent.click(toggle);
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    const tile = await screen.findByRole('button', { name: /Tea/ });
    await waitFor(() => expect(usePOSStore.getState().menuLoading).toBe(false));
    act(() => usePOSStore.getState().setSelectedCustomer({ id: 'C1', name: 'Guest', phone: '' }));
    fireEvent.click(tile);
    click('register_extras.send');
    await waitFor(() => expect(usePOSStore.getState().savedInvoice?.name).toBe('INV-1'));
    await waitFor(() => expect(toggle).toHaveAttribute('aria-expanded', 'false'));
  });
});
