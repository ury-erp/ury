import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { usePOSStore, type OrderItem } from '../../../store/pos-store';
import { BillHeader } from './BillHeader';
import { BillLines } from './BillLines';
import { MoreActions } from './MoreActions';
import { BillActionDialogs } from './BillActionDialogs';
import type { BillActions } from '../useBillActions';

vi.mock('../../../i18n', () => ({ t: (key: string) => key }));
vi.mock('../../../components/ProductDialog', () => ({ default: () => <div data-testid="product-dialog" /> }));
vi.mock('../../../components/CustomerPicker', () => ({ CustomerPicker: () => null }));
vi.mock('../../../components/TableSelectionDialog', () => ({ default: () => null }));
vi.mock('../../../lib/kot-status-api', () => ({ getOrderKotStatus: vi.fn().mockResolvedValue({ items: {} }) }));

const line = (over: Partial<OrderItem> = {}) =>
  ({ id: 'tea', item: 'tea', name: 'Tea', price: 5, quantity: 1.5, uniqueId: 'a', ...over }) as OrderItem;

beforeEach(() => {
  usePOSStore.setState({ activeOrders: [line()], savedInvoice: null, orderLoading: false, orderId: null });
});

describe('BillLines', () => {
  it('steps and types fractional quantities and hides zero rows', () => {
    usePOSStore.setState({ activeOrders: [line(), line({ uniqueId: 'z', name: 'Gone', quantity: 0 })] });
    render(<BillLines />);
    expect(screen.queryByText('Gone')).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'bill_lines.increase' }));
    expect(usePOSStore.getState().activeOrders[0].quantity).toBe(2.5);

    const input = screen.getByRole('spinbutton');
    fireEvent.change(input, { target: { value: '0.25' } });
    fireEvent.blur(input);
    expect(usePOSStore.getState().activeOrders[0].quantity).toBe(0.25);
  });

  it('holds the capacity limit', () => {
    render(<BillLines headroom={() => 0} />);
    expect(screen.getByRole('button', { name: 'bill_lines.increase' })).toBeDisabled();
  });

  it('reduces a saved printed row on the server', () => {
    const run = vi.fn();
    usePOSStore.setState({ activeOrders: [line({ invoiceItemName: 'row-1' })] });
    render(<BillLines reduce={{ reduceQty: { allowed: true, run }, reducingItemKey: null }} />);
    fireEvent.click(screen.getByRole('button', { name: 'bill_lines.decrease' }));
    expect(run).toHaveBeenCalledWith({ name: 'row-1', item_name: 'Tea', qty: 1.5 });
  });
});

describe('BillHeader', () => {
  it('asks before an order type change removes lines', async () => {
    const confirm = vi.fn(() => true);
    usePOSStore.setState({
      selectedOrderType: 'Take Away',
      isUpdatingOrder: false,
      switchOrderTypeKeepingCart: vi.fn().mockResolvedValue({ applied: false, removed: [line()], confirm }),
    });
    render(<BillHeader />);
    fireEvent.click(screen.getByRole('button', { name: 'order_types.delivery' }));

    await waitFor(() => expect(screen.getByText('bill_header.remove_title')).toBeInTheDocument());
    expect(confirm).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'bill_header.remove_confirm' }));
    expect(confirm).toHaveBeenCalled();
  });
});

describe('MoreActions', () => {
  it('lists unavailable actions with their reason', () => {
    const run = vi.fn();
    const off = { allowed: false, reason: 'why-not', run: vi.fn() };
    const actions = {
      print: { allowed: true, run }, isPrinting: false,
      reprintKot: off, split: off, merge: off, transferTable: off, transferCaptain: off, cancel: off,
    } as unknown as BillActions;
    render(<MoreActions actions={actions} />);
    fireEvent.click(screen.getByRole('button', { name: 'bill_actions.more' }));

    expect(screen.getByRole('button', { name: /bill_split.split_bill/ })).toBeDisabled();
    expect(screen.getAllByText('why-not')).toHaveLength(6);
    fireEvent.click(screen.getByRole('button', { name: /order.print/ }));
    expect(run).toHaveBeenCalled();
  });
});

describe('cancel dialog', () => {
  it('offers to keep or to cancel the order', () => {
    const setOpen = vi.fn();
    const confirm = vi.fn();
    const actions = {
      bill: { name: 'INV-1' },
      items: [],
      dialogs: {
        cancel: { open: true, reason: '', setReason: vi.fn(), isSubmitting: false, setOpen, confirm },
        split: { open: false },
        merge: { open: false },
        transfers: {},
      },
    } as unknown as BillActions;
    render(<BillActionDialogs actions={actions} />);

    fireEvent.click(screen.getByRole('button', { name: 'order.keep_order' }));
    expect(setOpen).toHaveBeenCalledWith(false);
    fireEvent.click(screen.getByRole('button', { name: 'order.cancel_order' }));
    expect(confirm).toHaveBeenCalled();
  });
});
