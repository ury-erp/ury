import { call, parseFrappeError } from '@ury/core';

/**
 * Loyalty panel API: thin wrappers over the masked cashier endpoints of the optional Happiol app
 * (`happiol.integrations.ury.cashier_api`). Nothing here runs unless the server says Happiol is installed
 * (`frappe.boot.happiol_installed`, set by `ury/www/pos.py`).
 *
 * The endpoints return only a first name + initial, the last four phone digits, the tier, the points balance and reward
 * names. The panel never receives (and so never shows) a full name, a full number or a ledger.
 */

const BASE = 'happiol.integrations.ury.cashier_api';

export interface LoyaltyReward {
  reward: string;
  name: string;
  points_cost: number;
  affordable: boolean;
}

export interface LoyaltyMember {
  found: boolean;
  /** Opaque member reference (never a name or number). */
  member?: string;
  /** True when this member is already the customer on the open bill. */
  on_bill?: boolean;
  /** First name and the initial of the last name, e.g. "Anita R." */
  name?: string;
  /** Last four digits only, e.g. "***4321" */
  phone?: string;
  tier?: string | null;
  status?: string;
  balance?: number;
  redeemable?: boolean;
  rewards?: LoyaltyReward[];
}

export interface RedeemLimits {
  active: boolean;
  code?: string | null;
  balance?: number;
  min_points?: number;
  max_points?: number;
  step?: number;
  paise_per_point?: number;
}

export interface LoyaltyPreview {
  invoice: string;
  total: number;
  enrolled: boolean;
  /** Masked card of the member already on the bill (present when enrolled). */
  card?: Omit<LoyaltyMember, 'found'>;
  earn: { points: number; eligible: boolean; reason: string };
  redeem: RedeemLimits | null;
  applied: { hold: string | null; points: number; discount: number };
}

export interface LoyaltyRedeemResult {
  hold: string;
  member: string;
  points: number;
  reward?: string | null;
  discount: number;
  total: number;
  rounded_total: number;
  status?: string;
}

export interface LoyaltyAuth {
  method: 'qr' | 'manager_pin';
  token?: string;
  manager?: string;
  pin?: string;
}

export interface LoyaltyOutcome {
  hold?: string | null;
  points?: number;
  status?: string;
  failed?: boolean;
  earned?: number;
}

/** True only when the server booted this page with Happiol installed. */
export function isHappiolInstalled(): boolean {
  if (typeof window === 'undefined') return false;
  const boot = (window as unknown as { frappe?: { boot?: { happiol_installed?: boolean } } }).frappe?.boot;
  return boot?.happiol_installed === true;
}

async function post<T>(method: string, args: Record<string, unknown>): Promise<T> {
  const res = await call.post(`${BASE}.${method}`, args);
  return (res as { message: T }).message;
}

export async function getPanelAccess(): Promise<{ allowed: boolean; redeem: boolean }> {
  try {
    return await post('panel_access', {});
  } catch {
    return { allowed: false, redeem: false };
  }
}

/** Find a member by mobile number. The bill decides the programme and company (the server never takes them from the browser). */
export const lookupMember = (query: string, invoice: string) => post<LoyaltyMember>('lookup', { query, invoice });

export const previewBill = (invoice: string) => post<LoyaltyPreview>('preview', { invoice });

/** Put the looked-up member's customer on the open bill (done on the server; the id is not returned). */
export const attachMember = (invoice: string, member: string) =>
  post<{ attached: boolean; member: string }>('attach', { invoice, member });

/** The customer now on the bill, read through the till's own POS Invoice permission (not from Happiol). */
export async function getBillCustomer(invoice: string): Promise<string | null> {
  const res = await call.get('frappe.client.get_value', { doctype: 'POS Invoice', filters: invoice, fieldname: 'customer' });
  return (res as { message?: { customer?: string } }).message?.customer ?? null;
}

export const redeemOnBill = (args: {
  invoice: string;
  requestId: string;
  points?: number;
  reward?: string;
  auth: LoyaltyAuth;
}) =>
  post<LoyaltyRedeemResult>('redeem', {
    invoice: args.invoice,
    request_id: args.requestId,
    points: args.points,
    reward: args.reward,
    auth: JSON.stringify(args.auth),
  });

export const releaseFromBill = (invoice: string) =>
  post<{ released: boolean; discount: number; total: number; rounded_total?: number }>('release', { invoice });

export const getLoyaltyOutcome = (invoice: string) => post<LoyaltyOutcome>('status', { invoice });

// ---- pure helpers (unit tested) ---------------------------------------------------------------------------------

/** A request id that satisfies the server rule (8 to 64 letters, digits, `_`, `-`). One id per distinct click: a retry reuses it. */
export function newRequestId(rand: () => string = () => Math.random().toString(36).slice(2)): string {
  const id = `ury-${Date.now().toString(36)}-${rand()}${rand()}`.replace(/[^A-Za-z0-9_-]/g, '');
  return id.slice(0, 64);
}

const CODE_RE = /\b((?:CASHIER|REDEEM|POS_REDEEM|EXECUTION_USER|PIN|STACKING|HOLD|INSUFFICIENT|BELOW|EXCEEDS|KILL|DISABLED|NO_|MEMBER|UNSUPPORTED|CASH_DISCOUNT)[A-Z0-9_]*)\b/;

/** The machine code in a server error ("CASHIER_DENIED: ..."), or null. */
export function loyaltyErrorCode(err: unknown): string | null {
  const m = CODE_RE.exec(parseFrappeError(err, ''));
  return m ? m[1] : null;
}

/** Codes the panel explains in the cashier's language (i18n key under `loyalty.err.`). */
export const KNOWN_ERROR_CODES = [
  'CASHIER_DENIED',
  'CASHIER_RATE_LIMITED',
  'CASHIER_NOT_ENROLLED',
  'CASHIER_INVOICE_NOT_DRAFT',
  'CASHIER_ATTACH_BLOCKED',
  'CASHIER_LOOKUP_REQUIRED',
  'CASHIER_HOLD_RELEASED',
  'CASHIER_QUERY_INVALID',
  'CASHIER_NO_PROGRAM',
  'CASHIER_DISABLED',
  'CASHIER_REWARD_INELIGIBLE',
  'CASHIER_DISCOUNT_NOT_APPLIED',
  'EXECUTION_USER_REQUIRED',
  'EXECUTION_USER_INVALID',
  'REDEEM_AUTH_REQUIRED',
  'REDEEM_AUTH_INVALID',
  'REDEEM_TOKEN_INVALID',
  'PIN_INVALID',
  'PIN_LOCKED',
  'REDEEM_CAP_EXCEEDED',
  'REDEEM_STEP_INVALID',
  'INSUFFICIENT_POINTS',
  'BELOW_MINIMUM',
  'STACKING_BLOCKED',
  'STACKING_PERCENT',
] as const;

export type LoyaltyErrorCode = (typeof KNOWN_ERROR_CODES)[number];

export function isKnownErrorCode(code: string | null): code is LoyaltyErrorCode {
  return !!code && (KNOWN_ERROR_CODES as readonly string[]).includes(code);
}

/** Points the cashier may type: a whole number between the minimum and the bill's maximum, in steps. */
export function clampPoints(raw: string, limits: Pick<RedeemLimits, 'min_points' | 'max_points' | 'step'> | null): number | null {
  const n = Number.parseInt(raw, 10);
  if (!Number.isFinite(n) || n <= 0 || !limits) return null;
  const max = limits.max_points ?? 0;
  if (max <= 0) return null;
  const step = limits.step && limits.step > 1 ? limits.step : 1;
  const stepped = Math.floor(Math.min(n, max) / step) * step;
  return stepped >= (limits.min_points ?? 0) && stepped > 0 ? stepped : null;
}

/** After billing, ask once or a few times whether the points were taken (the debit runs right after the bill commits). */
export async function waitForLoyaltyOutcome(
  invoice: string,
  fetchOutcome: (invoice: string) => Promise<LoyaltyOutcome> = getLoyaltyOutcome,
  opts: { tries?: number; delayMs?: number; sleep?: (ms: number) => Promise<void> } = {},
): Promise<LoyaltyOutcome> {
  const tries = opts.tries ?? 6;
  const delay = opts.delayMs ?? 1500;
  const sleep = opts.sleep ?? ((ms: number) => new Promise<void>((r) => setTimeout(r, ms)));
  let last: LoyaltyOutcome = {};
  for (let i = 0; i < tries; i += 1) {
    try {
      last = (await fetchOutcome(invoice)) || {};
    } catch {
      return last;
    }
    if (!last.hold || last.failed || (last.status && last.status !== 'Pending')) return last;
    await sleep(delay);
  }
  return last;
}
