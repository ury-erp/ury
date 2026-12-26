import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import PaymentDialog from './PaymentDialog';

const posts: Array<{ method: string; args: any }> = [];
const panel = vi.hoisted(() => ({ mount: vi.fn() }));

vi.mock('../store/pos-store', () => {
  const store = { paymentModes: ['Cash'], fetchPaymentModes: () => {}, posProfile: { enable_discount: 1, enable_payment_without_printing: 0 } };
  return { usePOSStore: () => store };
});
vi.mock('../lib/print', () => ({ printOrder: vi.fn() }));
vi.mock('@ury/core', () => ({
  formatCurrency: (amount: number) => `Rs. ${Number(amount).toFixed(2)}`,
  parseFrappeError: (err: any, fallback: string) => err?.message || fallback,
  call: {
    post: vi.fn(async (method: string, args: any) => {
      posts.push({ method, args });
      return { message: { name: 'INV001', status: 'Submitted' } };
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
vi.mock('../i18n', () => ({
  t: (key: string) => key,
  getActiveLanguage: () => 'en',
  getActiveDirection: () => 'ltr',
}));
vi.mock('/assets/demo/panel.js', () => panel);

const dialog = () => (
  <PaymentDialog
    order={{ invoice_printed: '1' }}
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
  />
);

const pay = async () => {
  fireEvent.click(screen.getByRole('button', { name: /^payment.pay_button/ }));
  await waitFor(() => expect(posts.some((p) => p.method.endsWith('make_invoice'))).toBe(true));
  return posts.find((p) => p.method.endsWith('make_invoice'))!.args;
};

describe('PaymentDialog payment panels', () => {
  beforeEach(() => {
    posts.length = 0;
    panel.mount.mockReset();
  });

  it('does nothing extra when no panel is registered', async () => {
    (window as any).frappe = { boot: {} };
    render(dialog());
    expect(document.querySelector('[data-payment-panel]')).toBeNull();
    expect(panel.mount).not.toHaveBeenCalled();
    const args = await pay();
    expect(args).toEqual({
      additionalDiscount: null,
      discountType: 'percentage',
      cashier: 'user1',
      customer: 'WALK-IN',
      invoice: 'INV001',
      owner: 'user1',
      payments: [{ mode_of_payment: 'Cash', amount: 200 }],
      pos_profile: 'POS001',
      table: null,
      submit_invoice: 1,
    });
    expect(posts).toHaveLength(1);
  });

  it('mounts a registered panel and applies what it reports', async () => {
    (window as any).frappe = { boot: { ury_payment_panels: [{ name: 'demo', script: '/assets/demo/panel.js' }] } };
    let ctx: any;
    const unmount = vi.fn();
    panel.mount.mockImplementation((_el: HTMLElement, c: any) => {
      ctx = c;
      return { unmount };
    });
    const { unmount: unmountDialog } = render(dialog());
    await waitFor(() => expect(panel.mount).toHaveBeenCalledTimes(1));
    expect(ctx).toMatchObject({ invoice: 'INV001', customer: 'WALK-IN', language: 'en', direction: 'ltr' });

    ctx.setDiscount({ amount: 50, roundedTotal: 150 });
    ctx.setCustomer('MEMBER-CUSTOMER');
    ctx.setPayload({ ref: 'H1' });
    await screen.findByTestId('payment-panel-discount');
    expect(screen.getByPlaceholderText('payment.discount_placeholder')).toBeDisabled();

    fireEvent.change(screen.getAllByPlaceholderText('payment.amount_placeholder')[0], { target: { value: '150' } });
    const args = await pay();
    expect(args.customer).toBe('MEMBER-CUSTOMER');
    expect(args.additionalDiscount).toBeNull();
    expect('discountType' in args).toBe(false); // the draft keeps the discount the panel's app put on it
    expect(args.payments).toEqual([{ mode_of_payment: 'Cash', amount: 150 }]);
    expect(args.extension_payload).toEqual({ demo: { ref: 'H1' } });

    unmountDialog();
    expect(unmount).toHaveBeenCalled();
  });
});
