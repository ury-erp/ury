import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Award, Search, X } from 'lucide-react';
import { Button, Input, showToast } from '@ury/ui';
import { formatCurrency, parseFrappeError } from '@ury/core';
import { t } from '../i18n';
import {
  clampPoints,
  getPanelAccess,
  isHappiolInstalled,
  isKnownErrorCode,
  loyaltyErrorCode,
  attachMember,
  getBillCustomer,
  lookupMember,
  newRequestId,
  previewBill,
  redeemOnBill,
  releaseFromBill,
  type LoyaltyAuth,
  type LoyaltyMember,
  type LoyaltyPreview,
} from '../lib/loyalty-api';

export interface LoyaltyDiscountChange {
  /** Loyalty discount now on the open bill (0 = none). */
  discount: number;
  /** Server-rounded total after the loyalty discount, when known. */
  roundedTotal: number | null;
  /** True for the first report after the panel opens (the bill may already carry points). */
  initial: boolean;
}

interface LoyaltyPanelProps {
  invoice: string;
  /** The customer currently on the bill. */
  customer: string;
  company?: string;
  disabled?: boolean;
  onDiscountChange: (change: LoyaltyDiscountChange) => void;
  /** The cashier chose another member for the bill. */
  onCustomerChange: (customer: string) => void;
}

type AuthMethod = LoyaltyAuth['method'];

/** Cashier-facing text for a server error: a translated explanation for known codes, else the server's own message. */
function describeError(err: unknown): string {
  const code = loyaltyErrorCode(err);
  if (isKnownErrorCode(code)) return t(`loyalty.err.${code}`);
  return parseFrappeError(err, t('loyalty.err.generic'));
}

/**
 * Loyalty at the bill: find a member by phone, see balance / earn preview, take points off the bill, remove them again.
 * Renders nothing unless Happiol is installed and this user's roles are allowed to use it (checked on the server).
 */
const LoyaltyPanel: React.FC<LoyaltyPanelProps> = ({ invoice, customer, company, disabled, onDiscountChange, onCustomerChange }) => {
  const installed = isHappiolInstalled();
  const [allowed, setAllowed] = useState<boolean | null>(null);
  const [query, setQuery] = useState('');
  const [member, setMember] = useState<LoyaltyMember | null>(null);
  const [notFound, setNotFound] = useState(false);
  const [preview, setPreview] = useState<LoyaltyPreview | null>(null);
  const [busy, setBusy] = useState<'find' | 'redeem' | 'release' | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [points, setPoints] = useState('');
  const [method, setMethod] = useState<AuthMethod>('manager_pin');
  const [token, setToken] = useState('');
  const [manager, setManager] = useState('');
  const [pin, setPin] = useState('');
  const requestIds = useRef<Map<string, string>>(new Map());
  const firstReport = useRef(true);

  const report = useCallback(
    (discount: number, roundedTotal: number | null) => {
      onDiscountChange({ discount, roundedTotal, initial: firstReport.current });
      firstReport.current = false;
    },
    [onDiscountChange],
  );

  const refreshPreview = useCallback(
    async () => {
      const p = await previewBill(invoice);
      setPreview(p);
      return p;
    },
    [invoice],
  );

  // Access, then the bill's current state, then the member already on the bill.
  useEffect(() => {
    if (!installed) return;
    let cancelled = false;
    (async () => {
      const access = await getPanelAccess();
      if (cancelled) return;
      setAllowed(access.allowed);
      if (!access.allowed) return;
      try {
        const p = await refreshPreview();
        if (cancelled) return;
        report(p.applied.discount, null);
        if (p.enrolled) {
          const m = await lookupMember(customer, company, invoice);
          if (!cancelled && m.found) setMember(m);
        }
      } catch (e) {
        if (!cancelled) setError(describeError(e));
      }
    })();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- runs once per opened bill
  }, [invoice]);

  if (!installed || !allowed) return null;

  const limits = preview?.redeem ?? null;
  const applied = preview?.applied ?? { hold: null, points: 0, discount: 0 };
  const onBill = !!member?.on_bill;
  const redeemActive = !!limits?.active;

  const handleFind = async () => {
    const q = query.trim();
    if (!q) return;
    setBusy('find');
    setError(null);
    setNotFound(false);
    try {
      const m = await lookupMember(q, company, invoice);
      if (!m.found) {
        setMember(null);
        setNotFound(true);
        return;
      }
      setMember(m);
    } catch (e) {
      setError(describeError(e));
    } finally {
      setBusy(null);
    }
  };

  const handleUseMember = async () => {
    if (!member?.member) return;
    setBusy('find');
    setError(null);
    try {
      await attachMember(invoice, member.member);
      const billCustomer = await getBillCustomer(invoice);
      if (billCustomer) onCustomerChange(billCustomer);
      setMember({ ...member, on_bill: true });
      await refreshPreview();
    } catch (e) {
      setError(describeError(e));
    } finally {
      setBusy(null);
    }
  };

  const authPayload = (): LoyaltyAuth | null => {
    if (method === 'qr') return token.trim() ? { method: 'qr', token: token.trim() } : null;
    return manager.trim() && pin ? { method: 'manager_pin', manager: manager.trim(), pin } : null;
  };

  // One request id per distinct click (same points / reward / customer): a retry after a lost response is the same hold.
  const requestIdFor = (key: string) => {
    let id = requestIds.current.get(key);
    if (!id) {
      id = newRequestId();
      requestIds.current.set(key, id);
    }
    return id;
  };

  const handleRedeem = async (reward?: { reward: string; points_cost: number }) => {
    setError(null);
    const pts = reward ? reward.points_cost : clampPoints(points, limits);
    if (!pts) {
      setError(t('loyalty.err.points_invalid'));
      return;
    }
    const auth = authPayload();
    if (!auth) {
      setError(t(method === 'qr' ? 'loyalty.err.token_required' : 'loyalty.err.pin_required'));
      return;
    }
    setBusy('redeem');
    try {
      const res = await redeemOnBill({
        invoice,
        requestId: requestIdFor(`${member?.member}|${reward ? `r:${reward.reward}` : `p:${pts}`}`),
        points: reward ? undefined : pts,
        reward: reward?.reward,
        auth,
      });
      setPin('');
      setToken('');
      setPoints('');
      showToast.success(t('loyalty.applied_toast', { points: res.points, amount: formatCurrency(res.discount) }));
      report(res.discount, res.rounded_total);
      await refreshPreview();
    } catch (e) {
      setPin('');
      setError(describeError(e));
    } finally {
      setBusy(null);
    }
  };

  const handleRelease = async () => {
    setBusy('release');
    setError(null);
    try {
      const res = await releaseFromBill(invoice);
      requestIds.current.clear();
      report(0, res.rounded_total ?? null);
      await refreshPreview();
    } catch (e) {
      setError(describeError(e));
    } finally {
      setBusy(null);
    }
  };

  const locked = !!disabled || busy !== null;

  return (
    <section className="space-y-3 mb-6 rounded-lg border border-border p-4" aria-label={t('loyalty.title')} data-testid="loyalty-panel">
      <h3 className="text-lg font-semibold flex items-center gap-2">
        <Award className="w-5 h-5" />
        {t('loyalty.title')}
      </h3>

      {error && (
        <div role="alert" className="p-3 bg-red-50 border border-red-200 rounded-lg text-red-700 text-sm" data-testid="loyalty-error">
          {error}
        </div>
      )}

      {applied.hold && applied.points > 0 ? (
        <div className="flex items-center justify-between gap-2 rounded-md bg-green-50 border border-green-200 p-3" data-testid="loyalty-applied">
          <span className="text-sm text-green-800">
            {t('loyalty.applied', { points: applied.points, amount: formatCurrency(applied.discount) })}
          </span>
          <Button size="sm" variant="outline" onClick={handleRelease} disabled={locked}>
            <X className="w-4 h-4 me-1" />
            {t('loyalty.remove')}
          </Button>
        </div>
      ) : (
        <>
          <div className="flex gap-2">
            <Input
              type="tel"
              inputMode="tel"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') void handleFind();
              }}
              placeholder={t('loyalty.search_placeholder')}
              aria-label={t('loyalty.search_placeholder')}
              size="sm"
              className="flex-1"
              disabled={locked}
            />
            <Button size="sm" onClick={handleFind} disabled={locked || !query.trim()}>
              <Search className="w-4 h-4 me-1" />
              {busy === 'find' ? t('loyalty.searching') : t('loyalty.find')}
            </Button>
          </div>

          {notFound && (
            <p role="status" className="text-sm text-gray-600" data-testid="loyalty-notfound">
              {t('loyalty.not_found')}
            </p>
          )}
        </>
      )}

      {member && (
        <div className="rounded-md bg-gray-50 p-3 text-sm space-y-1" data-testid="loyalty-member">
          <div className="flex justify-between">
            <span className="font-medium" data-testid="loyalty-member-name">{member.name}</span>
            <span className="text-gray-500" data-testid="loyalty-member-phone">{member.phone}</span>
          </div>
          <div className="flex justify-between text-gray-700">
            <span>{member.tier || t('loyalty.no_tier')}</span>
            <span data-testid="loyalty-balance">{t('loyalty.balance', { points: member.balance ?? 0 })}</span>
          </div>
          {member.status && member.status !== 'Active' && (
            <p className="text-amber-700">{t('loyalty.inactive')}</p>
          )}
          {!onBill && member.member && (
            <Button size="sm" variant="outline" className="mt-2" onClick={handleUseMember} disabled={locked}>
              {t('loyalty.use_member')}
            </Button>
          )}
        </div>
      )}

      {preview && preview.enrolled && (
        <p className="text-sm text-gray-700" data-testid="loyalty-earn">
          {preview.earn.eligible ? t('loyalty.earn', { points: preview.earn.points }) : t('loyalty.earn_none')}
        </p>
      )}
      {preview && !preview.enrolled && member && (
        <p className="text-sm text-gray-500">{t('loyalty.bill_customer_not_member')}</p>
      )}

      {onBill && member?.redeemable && redeemActive && !applied.hold && (
        <div className="space-y-3" data-testid="loyalty-redeem">
          <div className="flex gap-2 items-center">
            <Input
              type="number"
              min={limits?.min_points ?? 0}
              max={limits?.max_points ?? undefined}
              step={limits?.step && limits.step > 1 ? limits.step : 1}
              value={points}
              onChange={(e) => setPoints(e.target.value)}
              placeholder={t('loyalty.points_placeholder', { max: limits?.max_points ?? 0 })}
              aria-label={t('loyalty.points_placeholder', { max: limits?.max_points ?? 0 })}
              size="sm"
              className="flex-1"
              disabled={locked || !(limits?.max_points)}
            />
            <Button size="sm" variant="outline" onClick={() => setPoints(String(limits?.max_points ?? ''))} disabled={locked || !(limits?.max_points)}>
              {t('loyalty.use_max')}
            </Button>
          </div>
          {!limits?.max_points && <p className="text-sm text-gray-500">{t('loyalty.nothing_redeemable')}</p>}

          {(member.rewards ?? []).length > 0 && (
            <div className="flex flex-wrap gap-2" aria-label={t('loyalty.rewards')}>
              {(member.rewards ?? []).map((r) => (
                <Button
                  key={r.reward}
                  size="sm"
                  variant="outline"
                  disabled={locked || !r.affordable || !(limits?.max_points && limits.max_points >= r.points_cost)}
                  onClick={() => handleRedeem({ reward: r.reward, points_cost: r.points_cost })}
                  title={t('loyalty.reward_title', { points: r.points_cost })}
                >
                  {r.name} · {r.points_cost}
                </Button>
              ))}
            </div>
          )}

          <fieldset className="space-y-2" disabled={locked}>
            <legend className="text-sm font-medium text-gray-700">{t('loyalty.auth_title')}</legend>
            <div className="flex gap-2" role="group" aria-label={t('loyalty.auth_title')}>
              <Button type="button" size="sm" variant={method === 'manager_pin' ? 'default' : 'outline'} aria-pressed={method === 'manager_pin'} onClick={() => setMethod('manager_pin')}>
                {t('loyalty.auth_pin')}
              </Button>
              <Button type="button" size="sm" variant={method === 'qr' ? 'default' : 'outline'} aria-pressed={method === 'qr'} onClick={() => setMethod('qr')}>
                {t('loyalty.auth_card')}
              </Button>
            </div>
            {method === 'qr' ? (
              <Input type="password" autoComplete="off" value={token} onChange={(e) => setToken(e.target.value)} placeholder={t('loyalty.token_placeholder')} aria-label={t('loyalty.token_placeholder')} size="sm" />
            ) : (
              <div className="flex gap-2">
                <Input value={manager} onChange={(e) => setManager(e.target.value)} placeholder={t('loyalty.manager_placeholder')} aria-label={t('loyalty.manager_placeholder')} size="sm" className="flex-1" autoComplete="off" />
                <Input type="password" inputMode="numeric" autoComplete="off" value={pin} onChange={(e) => setPin(e.target.value)} placeholder={t('loyalty.pin_placeholder')} aria-label={t('loyalty.pin_placeholder')} size="sm" className="w-28" />
              </div>
            )}
          </fieldset>

          <Button size="sm" className="w-full" onClick={() => handleRedeem()} disabled={locked || !points}>
            {busy === 'redeem' ? t('loyalty.applying') : t('loyalty.apply')}
          </Button>
        </div>
      )}
    </section>
  );
};

export default LoyaltyPanel;
