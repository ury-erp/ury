import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import PaymentDialog from './PaymentDialog';

/**
 * The real PaymentDialog, the real LoyaltyPanel and the real loyalty-api: only the network (`call`) and the printer are mocked.
 * A cashier opens the bill, finds the member, puts points on the bill, and pays: the invoice save (`make_invoice`) must carry the
 * member's customer, no discount percentage, and the payment for the server's rounded total after the points.
 */
const calls: Array<{ method: string; args: any }> = [];
const server = vi.hoisted(() => ({ attached: false, applied: { hold: null as string | null, points: 0, discount: 0 } }));

const store = vi.hoisted(() => ({
  paymentModes: ['Cash'],
  fetchPaymentModes: () => {},
  posProfile: { enable_discount: 1, enable_payment_without_printing: 1 },
}));
vi.mock('../store/pos-store', () => ({ usePOSStore: () => store })); // a stable object, like zustand's
vi.mock('../lib/print', () => ({ printOrder: vi.fn().mockResolvedValue('qz') }));
vi.mock('@ury/core', () => ({
  formatCurrency: (amount: number) => `Rs. ${Number(amount).toFixed(2)}`,
  parseFrappeError: (err: any, fallback: string) => (typeof err === 'string' ? err : err?.message || fallback),
  call: {
    get: vi.fn(async (method: string, args: any) => {
      calls.push({ method, args });
      if (method === 'frappe.client.get_value') return { message: { customer: 'MEMBER-CUSTOMER' } };
      return { message: {} };
    }),
    post: vi.fn(async (method: string, args: any) => {
      calls.push({ method, args });
      const m = method.split('.').pop();
      if (method.startsWith('happiol.integrations.ury.cashier_api')) {
        if (m === 'panel_access') return { message: { allowed: true, redeem: true } };
        if (m === 'preview')
          return {
            message: {
              invoice: 'INV001', total: 200, enrolled: server.attached, earn: { points: server.attached ? 2 : 0, eligible: server.attached, reason: '' },
              redeem: server.attached ? { active: true, balance: 400, min_points: 10, max_points: 400, step: 1, paise_per_point: 50 } : null,
              applied: server.applied,
            },
          };
        if (m === 'lookup')
          return {
            message: {
              found: true, member: 'LA-MEM-9', on_bill: false, name: 'Anita R.', phone: '***1122', tier: 'Bronze', status: 'Active',
              balance: 400, redeemable: true, rewards: [],
            },
          };
        if (m === 'attach') {
          server.attached = true;
          return { message: { attached: true, member: 'LA-MEM-9' } };
        }
        if (m === 'redeem') {
          server.applied = { hold: 'H1', points: args.points, discount: 50 };
          return { message: { hold: 'H1', member: 'LA-MEM-9', points: args.points, discount: 50, total: 150, rounded_total: 150 } };
        }
        if (m === 'status') return { message: { hold: 'H1', status: 'Confirmed', points: 100 } };
      }
      return { message: { name: 'INV001', status: 'Draft' } };
    }),
  },
}));
vi.mock('@ury/ui', () => ({
  Button: ({ children, ...props }: any) => <button {...props}>{children}</button>,
  Input: ({ ...props }: any) => <input {...props} />,
  Dialog: ({ children, open }: any) => (open ? <div>{children}</div> : null),
  DialogContent: ({ children }: any) => <div>{children}</div>,
  showToast: { success: vi.fn(), error: vi.fn() },
}));
vi.mock('../i18n', () => ({ t: (key: string, params?: any) => (params ? `${key}: ${JSON.stringify(params)}` : key) }));

describe('PaymentDialog + LoyaltyPanel (network mocked only)', () => {
  beforeEach(() => {
    calls.length = 0;
    server.attached = false;
    server.applied = { hold: null, points: 0, discount: 0 };
    (window as any).frappe = { boot: { happiol_installed: true } };
  });

  it('saves the bill for the member with the points discount and no percentage', async () => {
    render(
      <PaymentDialog
        onClose={vi.fn()}
        grandTotal={200}
        roundedTotal={200}
        invoice="INV001"
        customer="WALK-IN"
        posProfile="POS001"
        table={null}
        cashier="user1"
        owner="user1"
        fetchOrders={vi.fn().mockResolvedValue(undefined)}
        clearSelectedOrder={vi.fn()}
      />,
    );
    fireEvent.change(await screen.findByLabelText('loyalty.search_placeholder'), { target: { value: '9847011122' } });
    fireEvent.click(screen.getByRole('button', { name: /loyalty.find/ }));
    fireEvent.click(await screen.findByRole('button', { name: 'loyalty.use_member' }));
    await screen.findByTestId('loyalty-redeem');
    fireEvent.change(screen.getByLabelText(/loyalty.points_placeholder/), { target: { value: '100' } });
    fireEvent.change(screen.getByLabelText('loyalty.manager_placeholder'), { target: { value: 'MGR-1' } });
    fireEvent.change(screen.getByLabelText('loyalty.pin_placeholder'), { target: { value: '1234' } });
    fireEvent.click(screen.getByRole('button', { name: 'loyalty.apply' }));
    await screen.findByTestId('loyalty-applied');

    // the dialog now shows the points on their own line and the total after them; the cashier's % input is off
    expect(screen.getByTestId('payment-loyalty-discount')).toHaveTextContent('-Rs. 50.00');
    expect(screen.getByPlaceholderText('payment.discount_placeholder')).toBeDisabled();
    const redeem = calls.find((c) => c.method.endsWith('cashier_api.redeem'))!;
    expect(redeem.args).toMatchObject({ invoice: 'INV001', points: 100 });
    expect(JSON.parse(redeem.args.auth)).toEqual({ method: 'manager_pin', manager: 'MGR-1', pin: '1234' });
    expect(calls.find((c) => c.method.endsWith('cashier_api.lookup'))!.args).toEqual({ query: '9847011122', invoice: 'INV001' });

    fireEvent.change(screen.getAllByPlaceholderText('payment.amount_placeholder')[0], { target: { value: '150' } });
    fireEvent.click(screen.getByRole('button', { name: /^payment.pay_button/ }));
    await waitFor(() => expect(calls.some((c) => c.method.endsWith('make_invoice'))).toBe(true));
    const save = calls.find((c) => c.method.endsWith('make_invoice'))!;
    expect(save.args.customer).toBe('MEMBER-CUSTOMER'); // the bill is paid for the member the server put on it
    expect(save.args.additionalDiscount).toBeNull();
    expect(save.args.invoice).toBe('INV001');
    expect(save.args.payments).toEqual([{ mode_of_payment: 'Cash', amount: 150 }]);
  });
});
