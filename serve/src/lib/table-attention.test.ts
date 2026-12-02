import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  ATTENTION_CLOCK_MS,
  fetchServerTimeOffsetMs,
  formatElapsedMinutes,
  minutesSinceTableTime,
  resolveAttentionThresholdMinutes,
} from './table-attention'

vi.mock('@ury/core', () => ({
  call: { get: vi.fn() },
}))

import { call } from '@ury/core'

const callGet = vi.mocked(call.get)

/** Fixed local wall-clock anchor: 2026-12-01 12:00:00 in the running timezone. */
const NOW = new Date(2026, 11, 1, 12, 0, 0).getTime()

describe('resolveAttentionThresholdMinutes', () => {
  it('accepts positive minute thresholds', () => {
    expect(resolveAttentionThresholdMinutes(15)).toBe(15)
    expect(resolveAttentionThresholdMinutes(0.5)).toBe(0.5)
  })

  it('rejects missing, zero, negative and non-finite thresholds', () => {
    expect(resolveAttentionThresholdMinutes(undefined)).toBeNull()
    expect(resolveAttentionThresholdMinutes(null)).toBeNull()
    expect(resolveAttentionThresholdMinutes(0)).toBeNull()
    expect(resolveAttentionThresholdMinutes(-5)).toBeNull()
    expect(resolveAttentionThresholdMinutes(NaN)).toBeNull()
    expect(resolveAttentionThresholdMinutes(Infinity)).toBeNull()
    expect(resolveAttentionThresholdMinutes('15')).toBeNull()
  })
})

describe('minutesSinceTableTime', () => {
  it('parses a bare HH:MM:SS time against the same day', () => {
    expect(minutesSinceTableTime('11:45:00', NOW)).toBe(15)
    expect(minutesSinceTableTime('11:45:26.537906', NOW)).toBe(15)
    expect(minutesSinceTableTime('10:00:00', NOW)).toBe(120)
  })

  it('parses full datetime values (space or ISO separator), keeping the date', () => {
    expect(minutesSinceTableTime('2026-12-01 11:45:00', NOW)).toBe(15)
    expect(minutesSinceTableTime('2026-12-01T11:45:00', NOW)).toBe(15)
    expect(minutesSinceTableTime('2026-11-30 11:45:00', NOW)).toBe(1455)
  })

  it('rounds to whole minutes', () => {
    expect(minutesSinceTableTime('11:59:31', NOW)).toBe(0)
    expect(minutesSinceTableTime('11:59:29', NOW)).toBe(1)
  })

  it('clamps future times to zero instead of going negative', () => {
    expect(minutesSinceTableTime('12:05:00', NOW)).toBe(0)
  })

  it('returns null for missing or unparseable values', () => {
    expect(minutesSinceTableTime(null, NOW)).toBeNull()
    expect(minutesSinceTableTime(undefined, NOW)).toBeNull()
    expect(minutesSinceTableTime('', NOW)).toBeNull()
    expect(minutesSinceTableTime('garbage', NOW)).toBeNull()
    expect(minutesSinceTableTime('2026-12-01', NOW)).toBeNull()
  })
})

describe('formatElapsedMinutes', () => {
  it('formats elapsed minutes compactly', () => {
    expect(formatElapsedMinutes(null)).toBeNull()
    expect(formatElapsedMinutes(0)).toBe('just now')
    expect(formatElapsedMinutes(5)).toBe('5m')
    expect(formatElapsedMinutes(59)).toBe('59m')
    expect(formatElapsedMinutes(61)).toBe('1h 1m')
    expect(formatElapsedMinutes(120)).toBe('2h')
  })
})

describe('fetchServerTimeOffsetMs', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    vi.setSystemTime(NOW)
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('resolves the offset between the server clock and the device clock', async () => {
    callGet.mockResolvedValue({ message: new Date(NOW + 5 * 60_000).toISOString() })
    await expect(fetchServerTimeOffsetMs()).resolves.toBe(5 * 60_000)
    expect(callGet).toHaveBeenCalledWith('ury.ury.api.ury_server_time.get_server_time')
  })

  it('falls back to 0 when the endpoint fails', async () => {
    callGet.mockRejectedValue(new Error('network down'))
    await expect(fetchServerTimeOffsetMs()).resolves.toBe(0)
  })

  it('falls back to 0 for missing or unparseable server times', async () => {
    callGet.mockResolvedValue({ message: 'not-a-date' })
    await expect(fetchServerTimeOffsetMs()).resolves.toBe(0)

    callGet.mockResolvedValue({} as never)
    await expect(fetchServerTimeOffsetMs()).resolves.toBe(0)
  })
})

describe('ATTENTION_CLOCK_MS', () => {
  it('ticks at least every 30 seconds', () => {
    expect(ATTENTION_CLOCK_MS).toBeLessThanOrEqual(30_000)
    expect(ATTENTION_CLOCK_MS).toBeGreaterThan(0)
  })
})
