import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import PaymentDialog from './PaymentDialog';
import { call } from '@ury/core';

const mockUsePOSStore = vi.fn();
vi.mock('../store/pos-store', () => ({ usePOSStore: () => mockUsePOSStore() }));
vi.mock('../lib/print', () => ({ printOrder: vi.fn().mockResolvedValue('qz') }));
vi.mock('@ury/core', () => ({
  formatCurrency: (amount: number) => `Rs. ${amount.toFixed(2)}`,
  parseFrappeError: vi.fn((err: any, fallback: string) => err?.message || fallback),
  call: { post: vi.fn().mockResolvedValue({ ok: true }) },
}));
vi.mock('@ury/ui', () => ({
  Button: ({ children, ...props }: any) => <button {...props}>{children}</button>,
  Input: ({ ...props }: any) => <input {...props} />,
  Dialog: ({ children, open }: any) => (open ? <div>{children}</div> : null),
  DialogContent: ({ children }: any) => <div>{children}</div>,
  showToast: { success: vi.fn(), error: vi.fn() },
}));
vi.mock('../i18n', () => ({ t: (key: string, params?: any) => (params ? `${key}: ${JSON.stringify(params)}` : key) }));

// The panel itself is tested in LoyaltyPanel.test.tsx; here it is a stub that reports a bill with points and picks a member.
const panel = vi.hoisted(() => ({ initial: { discount: 0, roundedTotal: null as number | null }, chooseCustomer: null as string | null }));
vi.mock('./LoyaltyPanel', () => ({
  default: ({ onDiscountChange, onCustomerChange }: any) => {
    return (
      <div data-testid="loyalty-stub">
        <button onClick={() => onDiscountChange({ ...panel.initial, initial: true })}>report-initial</button>
        <button onClick={() => onDiscountChange({ discount: 100, roundedTotal: 900, initial: false })}>report-applied</button>
        <button onClick={() => onDiscountChange({ discount: 0, roundedTotal: null, initial: false })}>report-removed</button>
        <button onClick={() => onCustomerChange(panel.chooseCustomer)}>choose-member</button>
      </div>
    );
  },
}));

const installed = vi.hoisted(() => ({ value: true }));
vi.mock('../lib/loyalty-api', () => ({
  isHappiolInstalled: () => installed.value,
  waitForLoyaltyOutcome: vi.fn().mockResolvedValue({ status: 'Confirmed', points: 200 }),
}));

const renderDialog = (over: Record<string, unknown> = {}) =>
  render(
    <PaymentDialog
      onClose={vi.fn()}
      grandTotal={1000}
      roundedTotal={1000}
      invoice="INV001"
      customer="GUEST"
      posProfile="POS001"
      table={null}
      cashier="user1"
      owner="user1"
      fetchOrders={vi.fn().mockResolvedValue(undefined)}
      clearSelectedOrder={vi.fn()}
      {...over}
    />,
  );

const pay = async () => {
  fireEvent.change(screen.getAllByPlaceholderText('payment.amount_placeholder')[0], { target: { value: '5000' } });
  fireEvent.click(screen.getByRole('button', { name: /payment.pay_button/ }));
  await waitFor(() => expect(call.post).toHaveBeenCalled());
};

describe('PaymentDialog with the loyalty panel', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    installed.value = true;
    panel.chooseCustomer = 'CUST-9';
    mockUsePOSStore.mockReturnValue({
      paymentModes: ['Cash'],
      fetchPaymentModes: vi.fn(),
      posProfile: { enable_discount: 1, enable_payment_without_printing: 1, company: 'Co' },
    });
  });

  it('shows no panel when Happiol is not installed', () => {
    installed.value = false;
    renderDialog();
    expect(screen.queryByTestId('loyalty-stub')).not.toBeInTheDocument();
  });

  it('takes the loyalty discount off the total, on its own line', () => {
    renderDialog();
    fireEvent.click(screen.getByText('report-applied'));
    expect(screen.getByTestId('payment-loyalty-discount')).toHaveTextContent('-Rs. 100.00');
    expect(screen.getByRole('button', { name: /payment.pay_button.*Rs. 900.00/ })).toBeInTheDocument();
  });

  it('the percentage discount is disabled while points are on the bill and comes back when they are removed', () => {
    renderDialog();
    const pct = () => screen.getByPlaceholderText('payment.discount_placeholder');
    expect(pct()).not.toBeDisabled();
    fireEvent.click(screen.getByText('report-applied'));
    expect(pct()).toBeDisabled();
    fireEvent.click(screen.getByText('report-removed'));
    expect(pct()).not.toBeDisabled();
  });

  it('removing the points restores the total', () => {
    renderDialog();
    fireEvent.click(screen.getByText('report-applied'));
    fireEvent.click(screen.getByText('report-removed'));
    expect(screen.queryByTestId('payment-loyalty-discount')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /payment.pay_button.*Rs. 1000.00/ })).toBeInTheDocument();
  });

  it('a bill that already carries points does not send its discount back as a percentage', async () => {
    // invoice already has Rs 100 off, all of it loyalty
    renderDialog({ grandTotal: 900, roundedTotal: 900, discountAmount: 100 });
    panel.initial = { discount: 100, roundedTotal: 900 };
    fireEvent.click(screen.getByText('report-initial'));
    await pay();
    const args = (call.post as any).mock.calls[0][1];
    expect(args.additionalDiscount).toBeNull();
    expect(screen.getByTestId('payment-loyalty-discount')).toBeInTheDocument();
  });

  it('bills the member the cashier chose, not the customer the dialog opened with', async () => {
    renderDialog();
    fireEvent.click(screen.getByText('choose-member'));
    await pay();
    expect((call.post as any).mock.calls[0][1].customer).toBe('CUST-9');
  });

  it('bills the original customer when no member was chosen', async () => {
    renderDialog();
    await pay();
    expect((call.post as any).mock.calls[0][1].customer).toBe('GUEST');
  });
});
