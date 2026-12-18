import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import LoyaltyPanel from './LoyaltyPanel';
import * as api from '../lib/loyalty-api';

vi.mock('../i18n', () => ({
  t: (key: string, params?: Record<string, unknown>) => (params ? `${key} ${JSON.stringify(params)}` : key),
}));

vi.mock('@ury/ui', async () => {
  const actual = await vi.importActual<typeof import('@ury/ui')>('@ury/ui');
  return { ...actual, showToast: { success: vi.fn(), error: vi.fn(), info: vi.fn(), warning: vi.fn() } };
});

vi.mock('../lib/loyalty-api', async () => {
  const actual = await vi.importActual<typeof import('../lib/loyalty-api')>('../lib/loyalty-api');
  return {
    ...actual,
    isHappiolInstalled: vi.fn(),
    getPanelAccess: vi.fn(),
    lookupMember: vi.fn(),
    attachMember: vi.fn(),
    getBillCustomer: vi.fn(),
    previewBill: vi.fn(),
    redeemOnBill: vi.fn(),
    releaseFromBill: vi.fn(),
  };
});

const m = vi.mocked(api);

const MEMBER = {
  found: true,
  member: 'LA-MEM-1',
  on_bill: true,
  name: 'Anita R.',
  phone: '***4321',
  tier: 'Gold',
  status: 'Active',
  balance: 500,
  redeemable: true,
  rewards: [{ reward: 'R1', name: 'Free coffee', points_cost: 100, affordable: true }],
};

const { found: _found, ...CARD } = MEMBER;
const preview = (over: Record<string, unknown> = {}) =>
  ({
    invoice: 'POS-1',
    total: 900,
    enrolled: true,
    card: CARD,
    earn: { points: 9, eligible: true, reason: '' },
    redeem: { active: true, balance: 500, min_points: 50, max_points: 450, step: 10, paise_per_point: 50 },
    applied: { hold: null, points: 0, discount: 0 },
    ...over,
  }) as api.LoyaltyPreview;

function setup(props: Partial<React.ComponentProps<typeof LoyaltyPanel>> = {}) {
  const onDiscountChange = vi.fn();
  const onCustomerChange = vi.fn();
  render(
    <LoyaltyPanel invoice="POS-1" onDiscountChange={onDiscountChange} onCustomerChange={onCustomerChange} {...props} />,
  );
  return { onDiscountChange, onCustomerChange };
}

beforeEach(() => {
  vi.resetAllMocks();
  m.isHappiolInstalled.mockReturnValue(true);
  m.getPanelAccess.mockResolvedValue({ allowed: true, redeem: true });
  m.previewBill.mockResolvedValue(preview());
  m.lookupMember.mockResolvedValue(MEMBER);
});

describe('LoyaltyPanel visibility', () => {
  it('renders nothing and calls nothing when Happiol is not installed', () => {
    m.isHappiolInstalled.mockReturnValue(false);
    const { container } = render(<LoyaltyPanel invoice="POS-1" onDiscountChange={vi.fn()} onCustomerChange={vi.fn()} />);
    expect(container).toBeEmptyDOMElement();
    expect(m.getPanelAccess).not.toHaveBeenCalled();
  });

  it('renders nothing for a user the server does not allow', async () => {
    m.getPanelAccess.mockResolvedValue({ allowed: false, redeem: false });
    const { container } = render(<LoyaltyPanel invoice="POS-1" onDiscountChange={vi.fn()} onCustomerChange={vi.fn()} />);
    await waitFor(() => expect(m.getPanelAccess).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
    expect(m.previewBill).not.toHaveBeenCalled();
  });
});

describe('LoyaltyPanel member and preview', () => {
  it('shows the member already on the bill, masked, with balance and the earn preview', async () => {
    const { onDiscountChange } = setup();
    expect(await screen.findByTestId('loyalty-member-name')).toHaveTextContent('Anita R.');
    expect(screen.getByTestId('loyalty-member-phone')).toHaveTextContent('***4321');
    expect(screen.getByTestId('loyalty-balance')).toHaveTextContent('500');
    expect(screen.getByTestId('loyalty-earn')).toHaveTextContent('"points":9');
    expect(onDiscountChange).toHaveBeenCalledWith({ discount: 0, roundedTotal: null, initial: true });
    expect(m.lookupMember).not.toHaveBeenCalled(); // the bill's own member comes from preview: no search, no audit row
  });

  it('searches by phone and offers to put the member on the bill', async () => {
    m.previewBill.mockResolvedValue(preview({ enrolled: false, card: undefined, redeem: null }));
    const user = userEvent.setup();
    const { onCustomerChange } = setup();
    await screen.findByLabelText('loyalty.search_placeholder');
    m.lookupMember.mockResolvedValue({ ...MEMBER, member: 'LA-MEM-9', on_bill: false });
    m.attachMember.mockResolvedValue({ attached: true, member: 'LA-MEM-9' });
    m.getBillCustomer.mockResolvedValue('CUST-9');
    await user.type(screen.getByLabelText('loyalty.search_placeholder'), '9876544321');
    await user.click(screen.getByRole('button', { name: /loyalty.find/ }));
    expect(await screen.findByTestId('loyalty-member-name')).toHaveTextContent('Anita R.');
    expect(m.lookupMember).toHaveBeenLastCalledWith('9876544321', 'POS-1');
    expect(screen.queryByTestId('loyalty-redeem')).not.toBeInTheDocument(); // not on the bill yet: no redeem controls
    m.previewBill.mockResolvedValue(preview());
    await user.click(screen.getByRole('button', { name: 'loyalty.use_member' }));
    await waitFor(() => expect(onCustomerChange).toHaveBeenCalledWith('CUST-9'));
    expect(m.attachMember).toHaveBeenCalledWith('POS-1', 'LA-MEM-9');
    expect(await screen.findByTestId('loyalty-redeem')).toBeInTheDocument();
  });

  it('explains why a member cannot be put on a bill that carries another member\'s points', async () => {
    m.previewBill.mockResolvedValue(preview({ enrolled: false, card: undefined, redeem: null }));
    const user = userEvent.setup();
    setup();
    await screen.findByLabelText('loyalty.search_placeholder');
    m.lookupMember.mockResolvedValue({ ...MEMBER, on_bill: false });
    m.attachMember.mockRejectedValue('CASHIER_ATTACH_BLOCKED: Remove the points from this bill before changing the member.');
    await user.type(screen.getByLabelText('loyalty.search_placeholder'), '9876544321');
    await user.click(screen.getByRole('button', { name: /loyalty.find/ }));
    await user.click(await screen.findByRole('button', { name: 'loyalty.use_member' }));
    expect(await screen.findByTestId('loyalty-error')).toHaveTextContent('loyalty.err.CASHIER_ATTACH_BLOCKED');
  });

  it('says so when no member matches', async () => {
    m.previewBill.mockResolvedValue(preview({ enrolled: false, card: undefined, redeem: null }));
    const user = userEvent.setup();
    setup();
    await screen.findByLabelText('loyalty.search_placeholder');
    m.lookupMember.mockResolvedValue({ found: false });
    await user.type(screen.getByLabelText('loyalty.search_placeholder'), '9000000001');
    await user.click(screen.getByRole('button', { name: /loyalty.find/ }));
    expect(await screen.findByTestId('loyalty-notfound')).toBeInTheDocument();
  });

  it('shows a clear error for a known server code', async () => {
    m.previewBill.mockResolvedValue(preview({ enrolled: false, card: undefined, redeem: null }));
    const user = userEvent.setup();
    setup();
    await screen.findByLabelText('loyalty.search_placeholder');
    m.lookupMember.mockRejectedValue('CASHIER_RATE_LIMITED: Too many requests. Wait a moment and try again.');
    await user.type(screen.getByLabelText('loyalty.search_placeholder'), '9876544321');
    await user.click(screen.getByRole('button', { name: /loyalty.find/ }));
    expect(await screen.findByTestId('loyalty-error')).toHaveTextContent('loyalty.err.CASHIER_RATE_LIMITED');
  });

  it('shows a server error from the first load', async () => {
    m.previewBill.mockRejectedValue('CASHIER_INVOICE_NOT_DRAFT: Loyalty works on the open bill.');
    setup();
    expect(await screen.findByTestId('loyalty-error')).toHaveTextContent('loyalty.err.CASHIER_INVOICE_NOT_DRAFT');
  });
});

describe('LoyaltyPanel redeem', () => {
  it('redeems points with a manager PIN, clears the secret, and reports the new discount', async () => {
    m.redeemOnBill.mockResolvedValue({ hold: 'H1', member: 'LA-MEM-1', points: 200, discount: 100, total: 800, rounded_total: 800 });
    const user = userEvent.setup();
    const { onDiscountChange } = setup();
    await screen.findByTestId('loyalty-redeem');
    m.previewBill.mockResolvedValue(preview({ applied: { hold: 'H1', points: 200, discount: 100 } }));
    await user.type(screen.getByLabelText(/loyalty.points_placeholder/), '207');
    await user.type(screen.getByLabelText('loyalty.manager_placeholder'), 'MGR-1');
    await user.type(screen.getByLabelText('loyalty.pin_placeholder'), '123456');
    await user.click(screen.getByRole('button', { name: 'loyalty.apply' }));
    await waitFor(() => expect(m.redeemOnBill).toHaveBeenCalledTimes(1));
    const arg = m.redeemOnBill.mock.calls[0][0];
    expect(arg).toMatchObject({ invoice: 'POS-1', points: 200, auth: { method: 'manager_pin', manager: 'MGR-1', pin: '123456' } });
    expect(arg.requestId).toMatch(/^[A-Za-z0-9_-]{8,64}$/);
    expect(await screen.findByTestId('loyalty-applied')).toHaveTextContent('"points":200');
    expect(onDiscountChange).toHaveBeenLastCalledWith({ discount: 100, roundedTotal: 800, initial: false });
  });

  it('keeps the same request id when the same click is retried after an error', async () => {
    m.redeemOnBill.mockRejectedValueOnce('REDEEM_AUTH_INVALID: nope').mockResolvedValue({ hold: 'H1', member: 'M', points: 100, discount: 50, total: 850, rounded_total: 850 });
    const user = userEvent.setup();
    setup();
    await screen.findByTestId('loyalty-redeem');
    await user.type(screen.getByLabelText(/loyalty.points_placeholder/), '100');
    await user.type(screen.getByLabelText('loyalty.manager_placeholder'), 'MGR-1');
    await user.type(screen.getByLabelText('loyalty.pin_placeholder'), '1111');
    await user.click(screen.getByRole('button', { name: 'loyalty.apply' }));
    expect(await screen.findByTestId('loyalty-error')).toHaveTextContent('loyalty.err.REDEEM_AUTH_INVALID');
    expect(screen.getByLabelText('loyalty.pin_placeholder')).toHaveValue(''); // a wrong PIN is not kept on screen
    await user.type(screen.getByLabelText('loyalty.pin_placeholder'), '2222');
    await user.click(screen.getByRole('button', { name: 'loyalty.apply' }));
    await waitFor(() => expect(m.redeemOnBill).toHaveBeenCalledTimes(2));
    expect(m.redeemOnBill.mock.calls[1][0].requestId).toBe(m.redeemOnBill.mock.calls[0][0].requestId);
  });

  it('clears the member card code after an error too', async () => {
    m.redeemOnBill.mockRejectedValue('REDEEM_TOKEN_INVALID: nope');
    const user = userEvent.setup();
    setup();
    await screen.findByTestId('loyalty-redeem');
    await user.click(screen.getByRole('button', { name: 'loyalty.auth_card' }));
    await user.type(screen.getByLabelText(/loyalty.points_placeholder/), '100');
    await user.type(screen.getByLabelText('loyalty.token_placeholder'), 'secret-token');
    await user.click(screen.getByRole('button', { name: 'loyalty.apply' }));
    expect(await screen.findByTestId('loyalty-error')).toHaveTextContent('loyalty.err.REDEEM_TOKEN_INVALID');
    expect(screen.getByLabelText('loyalty.token_placeholder')).toHaveValue('');
  });

  it('does not call the server without an authorisation', async () => {
    const user = userEvent.setup();
    setup();
    await screen.findByTestId('loyalty-redeem');
    await user.type(screen.getByLabelText(/loyalty.points_placeholder/), '100');
    await user.click(screen.getByRole('button', { name: 'loyalty.apply' }));
    expect(m.redeemOnBill).not.toHaveBeenCalled();
    expect(await screen.findByTestId('loyalty-error')).toHaveTextContent('loyalty.err.pin_required');
  });

  it('redeems a reward by its id', async () => {
    m.redeemOnBill.mockResolvedValue({ hold: 'H1', member: 'M', points: 100, reward: 'R1', discount: 50, total: 850, rounded_total: 850 });
    const user = userEvent.setup();
    setup();
    await screen.findByTestId('loyalty-redeem');
    await user.type(screen.getByLabelText('loyalty.manager_placeholder'), 'MGR-1');
    await user.type(screen.getByLabelText('loyalty.pin_placeholder'), '1111');
    await user.click(screen.getByRole('button', { name: /Free coffee/ }));
    await waitFor(() => expect(m.redeemOnBill).toHaveBeenCalled());
    expect(m.redeemOnBill.mock.calls[0][0]).toMatchObject({ reward: 'R1', points: undefined });
  });

  it('shows the applied points and removes them', async () => {
    m.previewBill.mockResolvedValue(preview({ applied: { hold: 'H1', points: 200, discount: 100 } }));
    m.releaseFromBill.mockResolvedValue({ released: true, discount: 0, total: 900, rounded_total: 900 });
    const user = userEvent.setup();
    const { onDiscountChange } = setup();
    expect(await screen.findByTestId('loyalty-applied')).toBeInTheDocument();
    expect(onDiscountChange).toHaveBeenCalledWith({ discount: 100, roundedTotal: null, initial: true });
    m.previewBill.mockResolvedValue(preview());
    await user.click(screen.getByRole('button', { name: /loyalty.remove/ }));
    await waitFor(() => expect(m.releaseFromBill).toHaveBeenCalledWith('POS-1'));
    await waitFor(() => expect(onDiscountChange).toHaveBeenLastCalledWith({ discount: 0, roundedTotal: 900, initial: false }));
    expect(screen.queryByTestId('loyalty-applied')).not.toBeInTheDocument();
  });

  it('offers no redeem controls when redemption is off or nothing is redeemable', async () => {
    m.previewBill.mockResolvedValue(preview({ redeem: { active: false, code: 'DISABLED' } }));
    setup();
    await screen.findByTestId('loyalty-member');
    expect(screen.queryByTestId('loyalty-redeem')).not.toBeInTheDocument();
  });
});
