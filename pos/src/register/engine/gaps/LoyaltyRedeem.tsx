import { useEffect, useState } from 'react';
import { formatCurrency } from '@ury/core';
import { Button, Input, cn } from '@ury/ui';
import { t } from '../../../i18n';
import { getLoyaltyInfo, type LoyaltyInfo } from '../../../lib/register-api';
import { usePOSStore } from '../../../store/pos-store';

export interface Redemption {
  points: number;
  amount: number;
}

export interface LoyaltyRedeemProps {
  customer: string;
  /** The bill total before redemption. */
  total: number;
  merged?: boolean;
  disabled?: boolean;
  /** Everything on one row. */
  inline?: boolean;
  onChange: (redemption: Redemption) => void;
}

/** Shown only for a customer with a loyalty programme and points this bill can take. */
export function LoyaltyRedeem({ customer, total, merged, disabled, inline, onChange }: LoyaltyRedeemProps) {
  const company = usePOSStore().posProfile?.company;
  const [info, setInfo] = useState<LoyaltyInfo | null>(null);
  const [value, setValue] = useState('');

  useEffect(() => {
    if (merged || !company || !customer || !(total > 0)) return;
    let stale = false;
    getLoyaltyInfo(customer, company, total)
      .then(answer => !stale && setInfo(answer))
      .catch(error => {
        console.error('Failed to fetch loyalty points:', error);
        if (!stale) setInfo(null);
      });
    return () => {
      stale = true;
    };
  }, [customer, company, total, merged]);

  const factor = info?.conversion_factor || 0;
  // The answer can be for an earlier total: never redeem more than the bill.
  const max = !merged && info?.loyalty_program && info.points > 0 && factor > 0
    ? Math.min(info.max_redeemable_points, Math.floor(total / factor + 1e-9))
    : 0;
  const points = Math.min(Math.max(0, Math.floor(Number(value) || 0)), max);
  const amount = Math.round(points * factor * 100) / 100;

  useEffect(() => {
    onChange({ points, amount });
    // Only a new redemption is reported.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [points, amount]);

  if (max <= 0) return null;

  return (
    <div className={inline ? 'flex items-center gap-2' : 'space-y-1'} data-testid="loyalty">
      <div className="flex items-center gap-2">
        <Input
          type="number"
          min="0"
          max={max}
          step="1"
          className="h-11 min-w-36 flex-1"
          aria-label={t('register_extras.loyalty_points')}
          placeholder={t('register_extras.loyalty_points')}
          value={value}
          disabled={disabled}
          onChange={event => setValue(event.target.value)}
        />
        <Button type="button" variant="outline" className="h-11" disabled={disabled} onClick={() => setValue(String(max))}>
          {t('register_extras.loyalty_use_max')}
        </Button>
      </div>
      {/* On one row there is space for one text: the redemption replaces the balance. */}
      {(!inline || points === 0) && (
        <p className={cn('text-xs text-gray-500', inline && 'max-w-32')}>
          {t('register_extras.loyalty_balance', { points: info!.points, max })}
        </p>
      )}
      {points > 0 && (
        <div
          className={cn(
            'text-green-600',
            inline ? 'flex max-w-32 flex-col text-xs' : 'flex justify-between gap-1 text-sm',
          )}
        >
          <span>{t('register_extras.loyalty_redeemed', { points })}</span>
          <span>-{formatCurrency(amount)}</span>
        </div>
      )}
    </div>
  );
}
