// Store and UI mocks are deliberately loose.
/* eslint-disable @typescript-eslint/no-explicit-any, no-restricted-syntax */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react';
import { call } from '@ury/core';
import { openPrintWindow, printOrder } from '../../lib/print';
import { payTargetFromSaved, quickCashAmounts, usePayment, type PaymentOptions } from './usePayment';
import { PayPanel } from './components/PayPanel';
import type { PayTarget, SavedInvoice } from './types';

const h = vi.hoisted(() => ({
  state: {} as any,
  dirty: false,
  user: null as any,
  reprint: false,
  marked: vi.fn(),
  fetch: vi.fn(),
  preview: vi.fn(),
  drawer: vi.fn(),
}));

vi.mock('../../store/pos-store', () => ({
  usePOSStore: Object.assign(() => h.state, { getState: () => h.state }),
  isCartDirty: () => h.dirty,
}));
vi.mock('../../store/root-store', () => ({
  useRootStore: (select: any) => select({ user: h.user }),
}));
vi.mock('./useBill', () => ({
  isReprintRequired: () => h.reprint,
  markBillPrinted: h.marked,
}));
vi.mock('../../lib/register-api', () => ({ previewBillDiscount: h.preview }));
vi.mock('../../lib/order-api', () => ({ fetchInvoiceByName: h.fetch }));
vi.mock('../../lib/print', () => ({
  openCashDrawer: h.drawer,
  printOrder: vi.fn(),
  openPrintWindow: vi.fn(),
  PrintBlockedError: class PrintBlockedError extends Error {
    constructor() {
      super('blocked');
    }
  },
}));
vi.mock('@ury/core', () => ({
  formatCurrency: (amount: number) => `Rs. ${amount.toFixed(2)}`,
  parseFrappeError: (err: any, fallback: string) => err?.message || fallback,
  call: { post: vi.fn() },
}));
vi.mock('@ury/ui', () => ({
  Button: ({ children, ...props }: any) => <button {...props}>{children}</button>,
  Input: (props: any) => <input {...props} />,
  showToast: { success: vi.fn(), error: vi.fn() },
}));
vi.mock('../../i18n', () => ({ t: (key: string) => key }));

const MAKE = 'ury.ury.doctype.ury_order.ury_order.make_invoice';
const SUBMIT = 'ury.ury.doctype.ury_order.ury_order.submit_order_invoice';

const target = (over: Partial<PayTarget> = {}): PayTarget => ({
  invoice: 'INV-1',
  customer: 'CUST',
  table: 'T1',
  grandTotal: 47.25,
  roundedTotal: 47,
  printed: false,
  mergedInvoice: null,
  ...over,
});

const printWindow = { close: vi.fn(), closed: false } as unknown as Window;

const setup = (over: Partial<PayTarget> = {}, options: PaymentOptions = {}) => {
  const value = target(over);
  return renderHook(() => usePayment(value, options));
};

const profile = (over: object = {}) => ({
  name: 'POS', cashier: 'cash@x', enable_discount: 1, enable_payment_without_printing: 0, ...over,
});

beforeEach(() => {
  vi.clearAllMocks();
  h.state = {
    paymentModes: ['Cash', 'Card'],
    fetchPaymentModes: vi.fn(),
    posProfile: profile(),
    currencySymbol: null,
    savedInvoice: null,
    selectedTable: 'T1',
    selectedRoom: null,
    loadSavedInvoice: vi.fn(),
  };
  h.dirty = false;
  h.user = { name: 'cash@x', roles: ['URY Cashier'] };
  h.reprint = false;
  h.fetch.mockResolvedValue({ name: 'INV-1', docstatus: 0 });
  vi.mocked(call.post).mockResolvedValue({} as any);
  vi.mocked(printOrder).mockResolvedValue('socket');
  vi.mocked(openPrintWindow).mockReturnValue(printWindow);
});

describe('print rule', () => {
  it('prints between a draft save and the submit when printing is required', async () => {
    const onPaid = vi.fn();
    const { result } = setup({}, { onPaid });
    expect(result.current.mode).toBe('print-and-pay');

    await act(() => result.current.pay());

    expect(vi.mocked(call.post).mock.calls.map(c => [c[0], (c[1] as any).submit_invoice])).toEqual([
      [MAKE, 0],
      [SUBMIT, undefined],
    ]);
    expect(printOrder).toHaveBeenCalledWith(expect.objectContaining({ orderId: 'INV-1', printWindow }));
    expect(h.marked).toHaveBeenCalledWith('INV-1');
    expect(onPaid).toHaveBeenCalledWith({ invoice: 'INV-1', change: 0 });
  });

  it.each([
    ['printed bill, printing required', {}, { printed: true }, false, 'pay'],
    ['printed bill that needs a reprint', {}, { printed: true }, true, 'print-and-pay'],
    ['bill changed after print on another till', {}, { printed: true, changedAfterPrint: true }, false, 'print-and-pay'],
    ['printing optional, toggle on by default', { enable_payment_without_printing: 1 }, {}, false, 'print-and-pay'],
  ])('%s', (_name, settings, over, reprint, mode) => {
    h.state.posProfile = profile(settings);
    h.reprint = reprint;
    expect(setup(over).result.current.mode).toBe(mode);
  });

  it('submits directly when printing is optional and switched off', async () => {
    h.state.posProfile = profile({ enable_payment_without_printing: 1 });
    const { result } = setup();
    act(() => result.current.setPrintInvoice(false));

    await act(() => result.current.pay());

    expect(call.post).toHaveBeenCalledTimes(1);
    expect(call.post).toHaveBeenCalledWith(MAKE, expect.objectContaining({ submit_invoice: 1 }));
    expect(openPrintWindow).not.toHaveBeenCalled();
    expect(printOrder).not.toHaveBeenCalled();
  });

  it('does not submit when the print throws, and refetches the bill', async () => {
    vi.mocked(printOrder).mockRejectedValue(new Error('offline'));
    const onPaid = vi.fn();
    const onFailed = vi.fn();
    const doc = { name: 'INV-1', docstatus: 0 };
    h.fetch.mockResolvedValue(doc);
    h.state.savedInvoice = { name: 'INV-1' };
    const { result } = setup({}, { onPaid, onFailed });

    await act(() => result.current.pay());

    expect(call.post).toHaveBeenCalledTimes(1);
    expect(h.marked).not.toHaveBeenCalled();
    expect(onPaid).not.toHaveBeenCalled();
    expect(h.fetch).toHaveBeenCalledWith('INV-1');
    expect(h.state.loadSavedInvoice).toHaveBeenCalledWith(doc, { table: 'T1', room: null });
    expect(onFailed).toHaveBeenCalledWith(expect.objectContaining({ invoice: doc }));
    expect(result.current.error).toContain('errors.print_failed');
  });

  it('stops before any request when the print window is blocked', async () => {
    vi.mocked(openPrintWindow).mockReturnValue(null);
    const { result } = setup();

    await act(() => result.current.pay());

    expect(call.post).not.toHaveBeenCalled();
    expect(printOrder).not.toHaveBeenCalled();
    expect(h.marked).not.toHaveBeenCalled();
    expect(result.current.error).toBe('blocked');
  });

  it('needs no window for QZ printing', async () => {
    h.state.posProfile = profile({ print_type: 'qz' });
    vi.mocked(openPrintWindow).mockReturnValue(null);
    const { result } = setup();

    await act(() => result.current.pay());

    expect(call.post).toHaveBeenCalledWith(SUBMIT, { invoice: 'INV-1' });
  });

  it('closes the window when the draft save fails', async () => {
    vi.mocked(call.post).mockRejectedValue(new Error('no'));
    const { result } = setup();

    await act(() => result.current.pay());

    expect(printWindow.close).toHaveBeenCalled();
    expect(printOrder).not.toHaveBeenCalled();
    expect(result.current.error).toBe('no');
  });

  it('does not print again when only the submit failed', async () => {
    vi.mocked(call.post).mockImplementation(((method: string) =>
      method === SUBMIT ? Promise.reject(new Error('no')) : Promise.resolve({})) as any);
    const { result } = setup();

    await act(() => result.current.pay());

    expect(result.current.mode).toBe('pay');
  });
});

describe('guards', () => {
  it('pays once on a double tap', async () => {
    const onPaid = vi.fn();
    const { result } = setup({ printed: true }, { onPaid });

    await act(async () => {
      const { pay } = result.current;
      await Promise.all([pay(), pay()]);
    });

    expect(call.post).toHaveBeenCalledTimes(1);
    expect(onPaid).toHaveBeenCalledTimes(1);
  });

  it('refuses a user without a billing role', async () => {
    h.state.posProfile = profile({ role_allowed_for_billing: [{ role: 'URY Manager' }] });
    const { result } = setup({ printed: true });

    await act(() => result.current.pay());

    expect(result.current.blockedReason).toBe('errors.billing_role_required');
    expect(call.post).not.toHaveBeenCalled();
  });

  it('refuses while the cart has unsent changes to this bill', async () => {
    h.state.savedInvoice = { name: 'INV-1' };
    h.dirty = true;
    const { result } = setup({ printed: true });

    await act(() => result.current.pay());

    expect(result.current.blocked).toBe('dirty');
    expect(call.post).not.toHaveBeenCalled();
  });

  it('sends no discount for a merged bill and collects the server total', async () => {
    const { result } = setup({ printed: true, mergedInvoice: 'INV-2', discountPercentage: 10, discountAmount: 5 });
    act(() => result.current.setDiscountValue('20'));
    act(() => result.current.applyDiscount());

    expect(result.current.discountLocked).toBe(true);
    expect(result.current.amountDue).toBe(47);
    await act(() => result.current.pay());

    expect(h.preview).not.toHaveBeenCalled();
    const payload = vi.mocked(call.post).mock.calls[0][1];
    expect(payload).not.toHaveProperty('additionalDiscount');
    expect(payload).not.toHaveProperty('discountType');
  });

  it('collects the server total for the discount already on the bill', () => {
    const { result } = setup({ grandTotal: 90.4, roundedTotal: 90, discountPercentage: 10, discountAmount: 10 });
    expect(result.current.amountDue).toBe(90);
  });

  it('sends loyalty points only when above 0 and collects the rest', async () => {
    const { result } = setup({ printed: true }, { loyaltyPoints: 7, loyaltyAmount: 7 });
    expect(result.current.amountDue).toBe(40);
    await act(() => result.current.pay());
    expect(call.post).toHaveBeenCalledWith(MAKE, expect.objectContaining({
      loyalty_points: 7,
      payments: [{ mode_of_payment: 'Cash', amount: 40 }],
    }));

    vi.mocked(call.post).mockClear();
    const none = setup({ invoice: 'INV-3', printed: true }, { loyaltyPoints: 0 });
    await act(() => none.result.current.pay());
    expect(vi.mocked(call.post).mock.calls[0][1]).not.toHaveProperty('loyalty_points');
  });
});

describe('discount preview', () => {
  const totals = (over: object) => ({
    discount_amount: 10, net_total: 90, total_taxes: 10.2, grand_total: 100.2, rounded_total: 100, ...over,
  });
  const apply = async (result: { current: ReturnType<typeof usePayment> }, value: string) => {
    act(() => result.current.setDiscountValue(value));
    await act(async () => result.current.applyDiscount());
  };

  it('takes the amount due from the server and blocks pay while it loads', async () => {
    let resolve!: (value: unknown) => void;
    h.preview.mockReturnValue(new Promise(done => { resolve = done; }));
    const { result } = setup({ printed: true, grandTotal: 111, roundedTotal: 111 });
    act(() => result.current.setDiscountValue('10'));
    act(() => result.current.applyDiscount());

    expect(h.preview).toHaveBeenCalledWith('INV-1', 'percentage', 10);
    expect(result.current.canPay).toBe(false);
    await act(async () => resolve(totals({})));

    expect(result.current.amountDue).toBe(100);
    expect(result.current.appliedDiscount).toBe(10);
    expect(result.current.canPay).toBe(true);
  });

  it('does not apply a discount the server refuses', async () => {
    h.preview.mockRejectedValue(new Error('cap'));
    const { result } = setup({ printed: true });
    await apply(result, '10');

    expect(result.current.error).toBe('cap');
    expect(result.current.appliedDiscount).toBe(0);
    expect(result.current.amountDue).toBe(47);
    await act(() => result.current.pay());
    expect(call.post).toHaveBeenCalledWith(MAKE, expect.objectContaining({ additionalDiscount: null }));
  });

  it('asks the server for the total when a stored discount is removed', async () => {
    h.preview.mockResolvedValue(totals({ discount_amount: 0, rounded_total: 111 }));
    const { result } = setup({ printed: true, grandTotal: 100, roundedTotal: 100, discountPercentage: 10, discountAmount: 11 });
    await act(async () => result.current.setDiscountValue(''));

    expect(h.preview).toHaveBeenCalledWith('INV-1', 'percentage', 0);
    expect(result.current.amountDue).toBe(111);
  });
});

describe('amounts', () => {
  it('reports shortfall and change', async () => {
    const onPaid = vi.fn();
    const { result } = setup({ printed: true }, { onPaid });

    act(() => result.current.setPaymentInput('Cash', '40'));
    expect(result.current.shortfall).toBe(7);
    expect(result.current.isShort).toBe(true);
    act(() => result.current.focusPaymentInput('Card'));
    expect(result.current.paymentInputs.Card).toBe('7');
    act(() => result.current.setPaymentInput('Card', ''));
    act(() => result.current.setPaymentInput('Cash', '50'));
    expect(result.current.change).toBe(3);

    await act(() => result.current.pay());
    expect(onPaid).toHaveBeenCalledWith({ invoice: 'INV-1', change: 3 });
  });

  it('refuses a short payment unless the profile allows partial payment', async () => {
    const { result } = setup({ printed: true });
    act(() => result.current.setPaymentInput('Cash', '40'));
    await act(() => result.current.pay());
    expect(result.current.canPay).toBe(false);
    expect(call.post).not.toHaveBeenCalled();

    h.state.posProfile = profile({ allow_partial_payment: 1 });
    const partial = setup({ invoice: 'INV-4', printed: true });
    act(() => partial.result.current.setPaymentInput('Cash', '40'));
    expect(partial.result.current.canPay).toBe(true);
  });

  it('uses the grand total when rounding is disabled', () => {
    const saved = { name: 'A', customer: 'C', table: 'T', roundedTotal: 0, grandTotal: 99.6, mergedTotal: 50.3, mergedInvoice: 'B' };
    expect(payTargetFromSaved(saved as SavedInvoice)).toMatchObject({ grandTotal: 149.9, roundedTotal: 149.9 });
  });

  it('offers the exact amount and larger round figures', () => {
    expect(quickCashAmounts(47)).toEqual([47, 50, 60, 100, 500]);
    expect(quickCashAmounts(100)).toEqual([100, 500, 1000]);
    expect(quickCashAmounts(0)).toEqual([]);
  });

  it('combines the totals of a merged bill', () => {
    const saved = { name: 'A', customer: 'C', table: 'T', roundedTotal: 100, grandTotal: 99.6, mergedTotal: 50, mergedInvoice: 'B' };
    expect(payTargetFromSaved(saved as SavedInvoice)).toMatchObject({ grandTotal: 150, roundedTotal: 150 });
  });
});

describe('PayPanel', () => {
  it('takes cash from a quick key, shows change, then prints and pays', async () => {
    const onPaid = vi.fn();
    render(<PayPanel target={target()} onPaid={onPaid} />);
    expect(screen.getByTestId('pay-amount-due').textContent).toBe('Rs. 47.00');

    fireEvent.click(screen.getByText('Rs. 50.00'));
    expect(screen.getByText('payment.change_due')).toBeInTheDocument();
    fireEvent.click(screen.getByText('payment.print_and_pay'));

    await waitFor(() => expect(onPaid).toHaveBeenCalledWith({ invoice: 'INV-1', change: 3 }));
  });

  it('labels the button Pay once printed and disables discount on a merged bill', () => {
    render(<PayPanel target={target({ printed: true, mergedInvoice: 'INV-2' })} />);
    expect(screen.getByTestId('pay-button').textContent).toBe('payment.pay');
    expect(screen.getByPlaceholderText('payment.discount_placeholder')).toBeDisabled();
  });
});

describe('usePayment cash drawer', () => {
  const run = async (mode: string, over: object) => {
    h.state.posProfile = profile({ enable_payment_without_printing: 1, ...over });
    const { result } = setup();
    act(() => result.current.setPrintInvoice(false));
    act(() => result.current.payWith(mode));
    await act(async () => { await result.current.pay(); });
  };

  it('opens only after a cash payment on a profile that enables it', async () => {
    await run('Card', { custom_enable_cash_drawer: 1 });
    await run('Cash', {});
    expect(h.drawer).not.toHaveBeenCalled();
  });

  it('opens after a confirmed cash submit', async () => {
    await run('Cash', { custom_enable_cash_drawer: 1 });
    expect(h.drawer).toHaveBeenCalledTimes(1);
  });
});

describe('PayPanel discount field', () => {
  it('is labelled and marked for keyboard use', () => {
    const { container } = render(<PayPanel target={target()} onPaid={vi.fn()} />);
    const input = container.querySelector('[data-discount-input]');
    expect(input).toHaveAttribute('aria-label', 'payment.discount');
  });
});

describe('money entry', () => {
  it('selects the filled amount on focus, so typing replaces it', async () => {
    const select = vi.spyOn(HTMLInputElement.prototype, 'select');
    render(<PayPanel target={target()} />);

    fireEvent.focus(screen.getByLabelText('Card'));

    await waitFor(() => expect(select).toHaveBeenCalled());
    expect(select.mock.contexts[0]).toBe(screen.getByLabelText('Card'));
    select.mockRestore();
  });

  it('refuses non-cash above the amount due, and says so', async () => {
    const { result } = setup();
    act(() => result.current.setPaymentInput('Cash', ''));
    act(() => result.current.setPaymentInput('Card', '4747'));

    expect(result.current.canPay).toBe(false);
    expect(result.current.blockedReason).toBe('payment.non_cash_over');
    await act(() => result.current.pay());
    expect(call.post).not.toHaveBeenCalled();

    act(() => result.current.setPaymentInput('Card', '47'));
    expect(result.current.canPay).toBe(true);
  });

  it('still gives change on cash next to another mode', () => {
    const { result } = setup();
    act(() => result.current.setPaymentInput('Card', '20'));
    act(() => result.current.setPaymentInput('Cash', '50'));

    expect(result.current.change).toBe(23);
    expect(result.current.canPay).toBe(true);
  });
});
