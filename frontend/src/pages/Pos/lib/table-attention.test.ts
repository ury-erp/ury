import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  fetchServerTimeOffsetMs,
  minutesSinceBareTime,
  resolveAttentionThreshold,
  tableNeedsAttention,
} from './table-attention';
import { call } from '@ury/core';

vi.mock('@ury/core', () => ({
  call: { get: vi.fn() },
}));

// 2026-12-01 12:00:00 local — a fixed anchor so elapsed math is deterministic.
const NOW = new Date(2026, 11, 1, 12, 0, 0).getTime();
const MIN = 60_000;

describe('minutesSinceBareTime', () => {
  it('parses a bare HH:MM:SS value', () => {
    expect(minutesSinceBareTime('11:15:00', NOW)).toBe(45);
    expect(minutesSinceBareTime('09:00:00', NOW)).toBe(180);
  });

  it('accepts single-digit hours and ignores fractional seconds', () => {
    expect(minutesSinceBareTime('9:05:00', NOW)).toBe(175);
    expect(minutesSinceBareTime('11:15:26.537906', NOW)).toBe(45);
  });

  it('rounds to the nearest minute', () => {
    expect(minutesSinceBareTime('11:29:20', NOW)).toBe(31);
    expect(minutesSinceBareTime('11:45:40', NOW)).toBe(14);
  });

  it('clamps future times to zero (midnight boundary)', () => {
    expect(minutesSinceBareTime('12:30:00', NOW)).toBe(0);
  });

  it('returns null for missing or unparseable values', () => {
    expect(minutesSinceBareTime(null, NOW)).toBeNull();
    expect(minutesSinceBareTime('', NOW)).toBeNull();
    expect(minutesSinceBareTime('not-a-time', NOW)).toBeNull();
    expect(minutesSinceBareTime('2024-01-01 10:00:00', NOW)).toBeNull();
  });
});

describe('resolveAttentionThreshold', () => {
  it('accepts positive numbers', () => {
    expect(resolveAttentionThreshold(30)).toBe(30);
    expect(resolveAttentionThreshold(0.5)).toBe(0.5);
  });

  it('rejects zero and negative values (feature off)', () => {
    expect(resolveAttentionThreshold(0)).toBeNull();
    expect(resolveAttentionThreshold(-15)).toBeNull();
  });

  it('rejects missing, NaN and non-numeric values', () => {
    expect(resolveAttentionThreshold(undefined)).toBeNull();
    expect(resolveAttentionThreshold(null)).toBeNull();
    expect(resolveAttentionThreshold(NaN)).toBeNull();
    expect(resolveAttentionThreshold('30')).toBeNull();
  });
});

describe('tableNeedsAttention', () => {
  const overThreshold = { occupied: 1, latest_invoice_time: '11:15:00' }; // 45m at NOW
  const exactThreshold = { occupied: 1, latest_invoice_time: '11:30:00' }; // 30m at NOW
  const underThreshold = { occupied: 1, latest_invoice_time: '11:45:00' }; // 15m at NOW

  it('flags occupied tables over the threshold', () => {
    expect(tableNeedsAttention(overThreshold, 30, NOW)).toBe(true);
  });

  it('flags occupied tables at exactly the threshold', () => {
    expect(tableNeedsAttention(exactThreshold, 30, NOW)).toBe(true);
  });

  it('does not flag occupied tables under the threshold', () => {
    expect(tableNeedsAttention(underThreshold, 30, NOW)).toBe(false);
  });

  it('never flags free tables, even with a stale timestamp', () => {
    expect(tableNeedsAttention({ occupied: 0, latest_invoice_time: '08:00:00' }, 30, NOW)).toBe(
      false
    );
  });

  it('does not flag occupied tables without a usable timestamp', () => {
    expect(tableNeedsAttention({ occupied: 1, latest_invoice_time: null }, 30, NOW)).toBe(false);
    expect(tableNeedsAttention({ occupied: 1, latest_invoice_time: 'garbage' }, 30, NOW)).toBe(
      false
    );
  });

  it('is disabled when the threshold is missing, zero, or non-numeric', () => {
    expect(tableNeedsAttention(overThreshold, null, NOW)).toBe(false);
    expect(tableNeedsAttention(overThreshold, 0, NOW)).toBe(false);
    expect(tableNeedsAttention(overThreshold, -5, NOW)).toBe(false);
  });

  it('tracks occupied/free transitions of the same table', () => {
    const table = { occupied: 1, latest_invoice_time: '11:15:00' };
    expect(tableNeedsAttention(table, 30, NOW)).toBe(true);
    table.occupied = 0;
    expect(tableNeedsAttention(table, 30, NOW)).toBe(false);
    table.occupied = 1;
    expect(tableNeedsAttention(table, 30, NOW)).toBe(true);
  });
});

describe('fetchServerTimeOffsetMs', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date(2026, 11, 1, 12, 0, 0));
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.clearAllMocks();
  });

  it('resolves to serverNow - Date.now()', async () => {
    vi.mocked(call.get).mockResolvedValue({ message: '2026-12-01T12:05:00' });
    await expect(fetchServerTimeOffsetMs()).resolves.toBe(5 * MIN);
  });

  it('drops microseconds before parsing', async () => {
    vi.mocked(call.get).mockResolvedValue({ message: '2026-12-01T12:05:00.123456' });
    await expect(fetchServerTimeOffsetMs()).resolves.toBe(5 * MIN);
  });

  it('falls back to 0 when the call fails', async () => {
    vi.mocked(call.get).mockRejectedValue(new Error('network down'));
    await expect(fetchServerTimeOffsetMs()).resolves.toBe(0);
  });

  it('falls back to 0 for unparseable or missing payloads', async () => {
    vi.mocked(call.get).mockResolvedValue({ message: 'garbage' });
    await expect(fetchServerTimeOffsetMs()).resolves.toBe(0);

    vi.mocked(call.get).mockResolvedValue({} as never);
    await expect(fetchServerTimeOffsetMs()).resolves.toBe(0);
  });
});
