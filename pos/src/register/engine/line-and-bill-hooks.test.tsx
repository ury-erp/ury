import { act, fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react';
import { createRef } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { showToast } from '@ury/ui';
import { getOpenBillsForTable, getPOSInvoices, searchPosInvoice } from '../../lib/invoice-api';
import { fetchInvoiceByName } from '../../lib/order-api';
import { usePOSStore, type OrderItem } from '../../store/pos-store';
import { BillHeader, type BillHeaderHandle } from './components/BillHeader';
import { RelatedBills } from './components/RelatedBills';
import { useLineActions } from './useLineActions';
import { billTotal, openTableBills, useOpenBills } from './useOpenBills';

vi.mock('../../i18n', () => ({ t: (key: string) => key }));
vi.mock('@ury/ui', async () => ({
  ...(await vi.importActual<object>('@ury/ui')),
  showToast: { error: vi.fn(), info: vi.fn(), success: vi.fn() },
}));
vi.mock('../../components/CustomerPicker', () => ({ CustomerPicker: () => <input aria-label="customer" /> }));
vi.mock('../../components/TableSelectionDialog', () => ({ default: () => <div data-testid="tables" /> }));
vi.mock('../../components/SplitGroupPanel', () => ({
  default: ({ onOpenInvoice }: { onOpenInvoice: (inv: object) => void }) => (
    <>
      <button onClick={() => onOpenInvoice({ name: 'SIB', docstatus: 0 })}>sibling</button>
      <button onClick={() => onOpenInvoice({ name: 'PAID', docstatus: 1 })}>paid sibling</button>
    </>
  ),
}));
vi.mock('../../components/MergedBillPanel', () => ({
  default: ({ order }: { order: { rounded_total: number } }) => <div>merged {order.rounded_total}</div>,
}));
vi.mock('../../lib/invoice-api', async () => ({
  ...(await vi.importActual<object>('../../lib/invoice-api')),
  getOpenBillsForTable: vi.fn(),
  getPOSInvoices: vi.fn(),
  searchPosInvoice: vi.fn(),
}));
vi.mock('../../lib/order-api', async () => ({
  ...(await vi.importActual<object>('../../lib/order-api')),
  fetchInvoiceByName: vi.fn(),
}));

const line = (over: Partial<OrderItem> = {}) =>
  ({ id: 'tea', item: 'tea', name: 'Tea', price: 5, quantity: 3, uniqueId: 'a', ...over }) as OrderItem;
const saved = (over: object = {}) => ({
  name: 'INV-1', status: 'Draft', printed: false, mergedInvoice: null, mergedTotal: 0,
  splitGroup: null, splitFrom: null, roundedTotal: 0, grandTotal: 12, modified: 'm1',
  snapshot: { lines: [] }, ...over,
});

beforeEach(() => {
  vi.clearAllMocks();
  usePOSStore.setState({
    activeOrders: [], savedInvoice: null, orderLoading: false, isUpdatingOrder: false,
    selectedOrderType: 'Take Away', selectedTable: null, orderComment: '', posProfile: null,
  });
});

describe('useLineActions', () => {
  it('reduces a printed row on the server, one step only', () => {
    const run = vi.fn();
    const printed = line({ invoiceItemName: 'row-1' });
    usePOSStore.setState({ activeOrders: [printed] });
    const { result } = renderHook(() => useLineActions({ reduce: { reduceQty: { allowed: true, run }, reducingItemKey: null } }));

    act(() => result.current.setQty(printed, 1));
    expect(showToast.error).toHaveBeenCalledWith('register_keys.use_minus');
    expect(run).not.toHaveBeenCalled();
    act(() => result.current.dec(printed));
    expect(run).toHaveBeenCalledWith({ name: 'row-1', item_name: 'Tea', qty: 3 });
    expect(usePOSStore.getState().activeOrders[0].quantity).toBe(3);
  });

  it('holds headroom, removes at zero and toggles later', () => {
    usePOSStore.setState({ activeOrders: [line()] });
    const { result } = renderHook(() => useLineActions({ headroom: () => 0 }));
    act(() => result.current.inc(line()));
    expect(usePOSStore.getState().activeOrders[0].quantity).toBe(3);
    expect(showToast.error).toHaveBeenCalledWith('cart.insufficient_capacity');

    act(() => result.current.toggleLater(line()));
    expect(usePOSStore.getState().activeOrders[0].fireLater).toBe(true);
    act(() => result.current.setQty(line(), 0));
    expect(usePOSStore.getState().activeOrders).toHaveLength(0);
  });
});

describe('open bills', () => {
  const page = (names: string[], hasMore = false) =>
    ({ invoices: names.map(name => ({ name })), hasMore }) as never;

  it('lists Outstanding bills with its own state, pages and searches', async () => {
    vi.mocked(getPOSInvoices).mockResolvedValueOnce(page(['A', 'B'], true)).mockResolvedValueOnce(page(['B', 'C']));
    vi.mocked(searchPosInvoice).mockResolvedValue({ data: [{ name: 'Z' }] });
    const { result } = renderHook(() => useOpenBills({ pageSize: 2 }));
    await waitFor(() => expect(result.current.bills).toHaveLength(2));
    expect(getPOSInvoices).toHaveBeenCalledWith({ status: 'Outstanding', limit: 2, limit_start: 0 });

    act(() => result.current.loadMore());
    await waitFor(() => expect(result.current.bills.map(b => b.name)).toEqual(['A', 'B', 'C']));
    expect(result.current.hasMore).toBe(false);

    vi.mocked(getPOSInvoices).mockResolvedValue(page(['A']));
    act(() => result.current.refresh());
    await waitFor(() => expect(getPOSInvoices).toHaveBeenLastCalledWith({ status: 'Outstanding', limit: 4, limit_start: 0 }));

    act(() => result.current.setSearch('z'));
    await waitFor(() => expect(result.current.bills.map(b => b.name)).toEqual(['Z']));
    expect(searchPosInvoice).toHaveBeenCalledWith('z', 'Outstanding');
  });

  it('asks the server for the newest first on every page', async () => {
    vi.mocked(getPOSInvoices).mockResolvedValue(page(['B', 'A'], true));
    const { result } = renderHook(() => useOpenBills({ pageSize: 2, newestFirst: true }));
    await waitFor(() => expect(result.current.bills.map(b => b.name)).toEqual(['B', 'A']));
    expect(getPOSInvoices).toHaveBeenCalledWith({ status: 'Outstanding', limit: 2, limit_start: 0, newest_first: 1 });

    act(() => result.current.loadMore());
    await waitFor(() => expect(getPOSInvoices).toHaveBeenLastCalledWith({ status: 'Outstanding', limit: 2, limit_start: 2, newest_first: 1 }));
  });

  it('returns the open bills of a table', async () => {
    vi.mocked(getOpenBillsForTable).mockResolvedValue([{ name: 'P', invoice_printed: 1 }] as never);
    await expect(openTableBills('T1')).resolves.toEqual([{ name: 'P', invoice_printed: 1 }]);
    expect(getOpenBillsForTable).toHaveBeenCalledWith('T1');
  });
});

describe('RelatedBills', () => {
  it('opens a sibling after the dirty confirm, and not a paid one', async () => {
    const loadSavedInvoice = vi.fn();
    vi.mocked(fetchInvoiceByName).mockResolvedValue({ name: 'SIB' } as never);
    usePOSStore.setState({
      activeOrders: [line()], savedInvoice: saved({ splitGroup: 'G' }) as never, loadSavedInvoice,
    });
    render(<RelatedBills />);

    fireEvent.click(screen.getByText('paid sibling'));
    expect(showToast.info).toHaveBeenCalledWith('register.bill_already_paid');
    fireEvent.click(screen.getByText('sibling'));
    fireEvent.click(await screen.findByRole('button', { name: 'register_extras.discard_confirm' }));
    await waitFor(() => expect(loadSavedInvoice).toHaveBeenCalledWith({ name: 'SIB' }));
  });

  it('shows the merged partner and a late printed bill', async () => {
    vi.mocked(fetchInvoiceByName).mockResolvedValue({ custom_printing_time: '2020-01-01 10:00:00' } as never);
    usePOSStore.setState({
      savedInvoice: saved({ printed: true, mergedInvoice: 'INV-2' }) as never,
      posProfile: { custom_invoice_warning_time: 5 } as never,
    });
    render(<RelatedBills />);
    expect(screen.getByText('merged 12')).toBeInTheDocument();
    expect(await screen.findByText('register.print_waiting')).toBeInTheDocument();
  });
});

describe('BillHeader controller', () => {
  it('edits the order note', async () => {
    render(<BillHeader />);
    fireEvent.click(screen.getByRole('button', { name: 'cart.add_comment' }));
    fireEvent.change(screen.getByRole('textbox', { name: /comment/i }), { target: { value: 'no nuts' } });
    fireEvent.click(screen.getByRole('button', { name: /save/i }));
    expect(usePOSStore.getState().orderComment).toBe('no nuts');
  });

  it('serves hot keys without the type buttons', async () => {
    const ref = createRef<BillHeaderHandle>();
    usePOSStore.setState({ selectedOrderType: 'Dine In' });
    render(<BillHeader ref={ref} hideTypes />);
    expect(screen.queryByRole('group', { name: 'bill_header.order_type' })).toBeNull();
    act(() => ref.current!.focusCustomer());
    expect(screen.getByLabelText('customer')).toHaveFocus();
    act(() => ref.current!.openTable());
    expect(screen.getByTestId('tables')).toBeInTheDocument();
  });
});

describe('billTotal', () => {
  it('adds the merged partner for a list row', () => {
    const row = { grand_total: 20.5, rounded_total: 0, custom_merged_total: 10 };
    expect(billTotal(row)).toBe(20.5);
    expect(billTotal({ ...row, custom_merged_pos_invoice: 'INV-2' })).toBe(30.5);
  });
});
