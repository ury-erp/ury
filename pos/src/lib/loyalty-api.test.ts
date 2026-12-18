import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  clampPoints,
  isHappiolInstalled,
  isKnownErrorCode,
  loyaltyErrorCode,
  newRequestId,
  waitForLoyaltyOutcome,
} from './loyalty-api';

const setBoot = (boot: unknown) => {
  (window as unknown as { frappe?: unknown }).frappe = boot === undefined ? undefined : { boot };
};

afterEach(() => setBoot(undefined));

describe('isHappiolInstalled', () => {
  it('is true only when the server booted the page with the flag', () => {
    setBoot({ happiol_installed: true });
    expect(isHappiolInstalled()).toBe(true);
  });

  it('is false without the flag, with a falsy flag, or without boot data', () => {
    expect(isHappiolInstalled()).toBe(false);
    setBoot({});
    expect(isHappiolInstalled()).toBe(false);
    setBoot({ happiol_installed: false });
    expect(isHappiolInstalled()).toBe(false);
    setBoot({ happiol_installed: 'yes' });
    expect(isHappiolInstalled()).toBe(false);
  });
});

describe('newRequestId', () => {
  it('satisfies the server rule (8 to 64 letters, digits, _ or -)', () => {
    for (let i = 0; i < 20; i += 1) {
      expect(newRequestId()).toMatch(/^[A-Za-z0-9_-]{8,64}$/);
    }
  });

  it('strips unsafe characters and is capped', () => {
    const id = newRequestId(() => ' !@#$%^&*()'.repeat(10) + 'abcdef');
    expect(id).toMatch(/^[A-Za-z0-9_-]{8,64}$/);
    expect(newRequestId(() => 'x'.repeat(100)).length).toBeLessThanOrEqual(64);
  });
});

describe('loyaltyErrorCode', () => {
  it('reads the code from a server message string', () => {
    expect(loyaltyErrorCode('CASHIER_DENIED: You are not permitted to use loyalty at the till.')).toBe('CASHIER_DENIED');
    expect(loyaltyErrorCode('REDEEM_AUTH_REQUIRED: Redeeming needs a QR scan or a manager PIN.')).toBe('REDEEM_AUTH_REQUIRED');
    expect(loyaltyErrorCode('Loyalty points cannot be redeemed: the execution user is not usable. [EXECUTION_USER_INVALID]')).toBe(
      'EXECUTION_USER_INVALID',
    );
  });

  it('reads it from a Frappe error object', () => {
    const err = { _server_messages: JSON.stringify([JSON.stringify({ message: 'CASHIER_RATE_LIMITED: Too many requests.' })]) };
    expect(loyaltyErrorCode(err)).toBe('CASHIER_RATE_LIMITED');
  });

  it('is null for text without a code', () => {
    expect(loyaltyErrorCode('Network down')).toBeNull();
    expect(loyaltyErrorCode(null)).toBeNull();
  });
});

describe('isKnownErrorCode', () => {
  it('knows the codes the panel explains and nothing else', () => {
    expect(isKnownErrorCode('PIN_LOCKED')).toBe(true);
    expect(isKnownErrorCode('SOMETHING_ELSE')).toBe(false);
    expect(isKnownErrorCode(null)).toBe(false);
  });
});

describe('clampPoints', () => {
  const limits = { min_points: 50, max_points: 450, step: 10 };

  it('rounds down to the step and caps at the bill maximum', () => {
    expect(clampPoints('200', limits)).toBe(200);
    expect(clampPoints('207', limits)).toBe(200);
    expect(clampPoints('9999', limits)).toBe(450);
  });

  it('refuses below the minimum, non-numbers and no limits', () => {
    expect(clampPoints('40', limits)).toBeNull();
    expect(clampPoints('abc', limits)).toBeNull();
    expect(clampPoints('-5', limits)).toBeNull();
    expect(clampPoints('0', limits)).toBeNull();
    expect(clampPoints('100', null)).toBeNull();
    expect(clampPoints('100', { min_points: 0, max_points: 0, step: 1 })).toBeNull();
  });
});

describe('waitForLoyaltyOutcome', () => {
  const noSleep = () => Promise.resolve();

  it('returns at once when the bill carried no points', async () => {
    const fetchOutcome = vi.fn().mockResolvedValue({ hold: null });
    await waitForLoyaltyOutcome('POS-1', fetchOutcome, { sleep: noSleep });
    expect(fetchOutcome).toHaveBeenCalledTimes(1);
  });

  it('polls until the debit is confirmed', async () => {
    const fetchOutcome = vi
      .fn()
      .mockResolvedValueOnce({ hold: 'H1', status: '' })
      .mockResolvedValueOnce({ hold: 'H1', status: '' })
      .mockResolvedValueOnce({ hold: 'H1', status: 'Confirmed', points: 200 });
    const out = await waitForLoyaltyOutcome('POS-1', fetchOutcome, { sleep: noSleep });
    expect(out.status).toBe('Confirmed');
    expect(fetchOutcome).toHaveBeenCalledTimes(3);
  });

  it('reports a failed debit immediately', async () => {
    const fetchOutcome = vi.fn().mockResolvedValue({ hold: 'H1', status: 'Failed: EXECUTION_USER_INVALID', failed: true });
    const out = await waitForLoyaltyOutcome('POS-1', fetchOutcome, { sleep: noSleep });
    expect(out.failed).toBe(true);
    expect(fetchOutcome).toHaveBeenCalledTimes(1);
  });

  it('gives up after the tries and never throws', async () => {
    const pending = vi.fn().mockResolvedValue({ hold: 'H1', status: '' });
    await waitForLoyaltyOutcome('POS-1', pending, { tries: 3, sleep: noSleep });
    expect(pending).toHaveBeenCalledTimes(3);
    const broken = vi.fn().mockRejectedValue(new Error('offline'));
    await expect(waitForLoyaltyOutcome('POS-1', broken, { sleep: noSleep })).resolves.toEqual({});
  });
});
