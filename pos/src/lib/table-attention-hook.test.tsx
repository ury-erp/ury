import { StrictMode } from 'react';
import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ATTENTION_REFRESH_INTERVAL_MS, useAttentionClock } from './table-attention';
import { call } from '@ury/core';

vi.mock('@ury/core', () => ({
  call: { get: vi.fn() },
}));

const MIN = 60_000;

/** Flush the pending offset fetch and any microtasks queued inside act(). */
async function flush() {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(0);
  });
}

function setVisibility(state: 'visible' | 'hidden') {
  Object.defineProperty(document, 'visibilityState', { value: state, configurable: true });
}

describe('useAttentionClock', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date(2026, 11, 1, 12, 0, 0));
    setVisibility('visible');
    vi.mocked(call.get).mockResolvedValue({ message: '2026-12-01T12:00:00' });
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.clearAllMocks();
  });

  it('starts at the current time and ticks at least every 30 seconds', async () => {
    const { result } = renderHook(() => useAttentionClock());
    await flush();

    expect(result.current.nowMs).toBe(new Date(2026, 11, 1, 12, 0, 0).getTime());

    await act(async () => {
      await vi.advanceTimersByTimeAsync(ATTENTION_REFRESH_INTERVAL_MS);
    });
    expect(result.current.nowMs).toBe(new Date(2026, 11, 1, 12, 0, 30).getTime());

    await act(async () => {
      await vi.advanceTimersByTimeAsync(ATTENTION_REFRESH_INTERVAL_MS * 2);
    });
    expect(result.current.nowMs).toBe(new Date(2026, 11, 1, 12, 1, 30).getTime());
  });

  it('updates immediately when the tab becomes visible again, not while hidden', async () => {
    const { result } = renderHook(() => useAttentionClock());
    await flush();

    setVisibility('hidden');
    const hiddenNow = result.current.nowMs;
    await act(async () => {
      document.dispatchEvent(new Event('visibilitychange'));
    });
    expect(result.current.nowMs).toBe(hiddenNow); // hidden → no refresh

    setVisibility('visible');
    vi.setSystemTime(new Date(2026, 11, 1, 12, 7, 0));
    await act(async () => {
      document.dispatchEvent(new Event('visibilitychange'));
    });
    expect(result.current.nowMs).toBe(new Date(2026, 11, 1, 12, 7, 0).getTime());
  });

  it('applies the one-shot server offset once and keeps ticking on top of it', async () => {
    vi.mocked(call.get).mockResolvedValue({ message: '2026-12-01T12:10:00' }); // server 10m ahead

    const { result } = renderHook(() => useAttentionClock());
    await flush();

    expect(call.get).toHaveBeenCalledTimes(1);
    expect(result.current.serverTimeOffsetMs).toBe(10 * MIN);
    expect(result.current.nowMs).toBe(new Date(2026, 11, 1, 12, 10, 0).getTime());

    await act(async () => {
      await vi.advanceTimersByTimeAsync(ATTENTION_REFRESH_INTERVAL_MS);
    });
    expect(result.current.nowMs).toBe(new Date(2026, 11, 1, 12, 10, 30).getTime());
    expect(call.get).toHaveBeenCalledTimes(1); // never re-fetched per tick
  });

  it('keeps the device clock when the server-time fetch fails', async () => {
    vi.mocked(call.get).mockRejectedValue(new Error('network down'));

    const { result } = renderHook(() => useAttentionClock());
    await flush();

    expect(result.current.serverTimeOffsetMs).toBe(0);
    expect(result.current.nowMs).toBe(new Date(2026, 11, 1, 12, 0, 0).getTime());
  });

  it('cleans up its interval and visibility listener on unmount', async () => {
    const setIntervalSpy = vi.spyOn(window, 'setInterval');
    const clearIntervalSpy = vi.spyOn(window, 'clearInterval');
    const addSpy = vi.spyOn(document, 'addEventListener');
    const removeSpy = vi.spyOn(document, 'removeEventListener');

    const { result, unmount } = renderHook(() => useAttentionClock());
    await flush();

    const created = setIntervalSpy.mock.calls.filter(
      ([, ms]) => ms === ATTENTION_REFRESH_INTERVAL_MS
    ).length;
    expect(created).toBe(1);
    expect(
      addSpy.mock.calls.filter(([type]) => type === 'visibilitychange')
    ).toHaveLength(1);

    const lastNowMs = result.current.nowMs;
    unmount();

    expect(clearIntervalSpy).toHaveBeenCalledTimes(1);
    expect(
      removeSpy.mock.calls.filter(([type]) => type === 'visibilitychange')
    ).toHaveLength(1);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(ATTENTION_REFRESH_INTERVAL_MS * 3);
    });
    expect(result.current.nowMs).toBe(lastNowMs); // no ticks after unmount
  });

  it('never accumulates duplicate timers across StrictMode remounts', async () => {
    const setIntervalSpy = vi.spyOn(window, 'setInterval');
    const clearIntervalSpy = vi.spyOn(window, 'clearInterval');

    const { unmount } = renderHook(() => useAttentionClock(), { wrapper: StrictMode });
    await flush();

    const created = setIntervalSpy.mock.calls.filter(
      ([, ms]) => ms === ATTENTION_REFRESH_INTERVAL_MS
    ).length;
    // Dev StrictMode mounts, cleans up, and remounts: at most one live interval.
    expect(created - clearIntervalSpy.mock.calls.length).toBe(1);

    unmount();
    expect(clearIntervalSpy.mock.calls.length).toBe(created);
  });
});
