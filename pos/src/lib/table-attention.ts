import { useEffect, useState } from 'react';
import { call } from '@ury/core';
import type { Table } from './table-api';

/**
 * How often (ms) the tables screen re-evaluates attention badges while the tab
 * is open, so a table that crosses its threshold lights up without any user
 * interaction. The badge must never be staler than this.
 */
export const ATTENTION_REFRESH_INTERVAL_MS = 30_000;

const BARE_TIME_PATTERN = /^(\d{1,2}):(\d{2}):(\d{2})/;

/**
 * Minutes elapsed since a bare "HH:MM:SS(.ffffff)" Frappe `Time` value,
 * anchored to the `nowMs` epoch.
 *
 * `URY Table.latest_invoice_time` has no date component, so
 * `new Date("16:45:26")` is invalid ISO and never parses. Anchoring the value
 * to "today" (in the same local frame as `nowMs`) is the only way to get a
 * real elapsed duration out of it. This assumes the table was last occupied
 * today; right after midnight it can undercount for a table open since the
 * previous day — an inherent limit of a Time-only field, not something a
 * client-side parse can fully correct (same trade-off as the captain screen's
 * `minutesElapsed`).
 */
export function minutesSinceBareTime(time: string | null, nowMs: number): number | null {
  if (!time) return null;
  const match = BARE_TIME_PATTERN.exec(time);
  if (!match) return null;

  const [, hours, minutes, seconds] = match;
  const started = new Date(nowMs);
  started.setHours(Number(hours), Number(minutes), Number(seconds), 0);

  const startedMs = started.getTime();
  if (Number.isNaN(startedMs)) return null;

  return Math.max(0, Math.round((nowMs - startedMs) / 60000));
}

/**
 * The attention threshold is configured per POS Profile (`table_attention_time`,
 * surfaced as `posProfile.tableAttention` on the cached combined profile).
 * Positive numbers only: zero or a missing/non-numeric value means the feature
 * is off and no badge ever renders.
 */
export function resolveAttentionThreshold(tableAttention: unknown): number | null {
  return typeof tableAttention === 'number' &&
    Number.isFinite(tableAttention) &&
    tableAttention > 0
    ? tableAttention
    : null;
}

/**
 * Occupied-only check for the attention badge, matching legacy urypos
 * behavior: any occupied table (`occupied === 1`) whose bill has been open at
 * least `thresholdMinutes` qualifies. There is deliberately no billed-status
 * exclusion here — a billed-but-still-occupied table still needs clearing.
 */
export function tableNeedsAttention(
  table: Pick<Table, 'occupied' | 'latest_invoice_time'>,
  thresholdMinutes: number | null,
  nowMs: number
): boolean {
  if (thresholdMinutes === null || thresholdMinutes <= 0 || table.occupied !== 1) return false;
  const elapsedMinutes = minutesSinceBareTime(table.latest_invoice_time, nowMs);
  return elapsedMinutes !== null && elapsedMinutes >= thresholdMinutes;
}

/**
 * One-shot `serverNow - Date.now()` offset from the existing
 * `ury.ury.api.ury_server_time.get_server_time` endpoint (the same one the POS
 * Closing Entry clock-integrity check uses), so elapsed-time math lines up
 * with `latest_invoice_time`'s site-timezone value instead of the viewing
 * device's possibly wrong or differently-zoned clock. Any failure resolves to
 * 0, i.e. the safe device-clock fallback — a wrong clock may skew the badge,
 * but the screen never breaks because of this call.
 */
export async function fetchServerTimeOffsetMs(): Promise<number> {
  try {
    const response = await call.get<{ message: string }>(
      'ury.ury.api.ury_server_time.get_server_time'
    );
    const message = response?.message;
    if (!message) return 0;

    // Microseconds are dropped before parsing (mirrors getServerNow in
    // POSClosingDialog) — Date parsing of fractional seconds beyond
    // milliseconds is inconsistent across browsers.
    const [datePart, timePartWithMicros = '00:00:00'] = message.split('T');
    const timePart = timePartWithMicros.split('.')[0];
    const serverNow = new Date(`${datePart}T${timePart}`).getTime();
    if (Number.isNaN(serverNow)) return 0;

    return serverNow - Date.now();
  } catch {
    return 0;
  }
}

/**
 * Server-anchored wall clock for the tables screen: the device's own
 * `Date.now()` plus the one-shot server offset, ticked forward on a fixed
 * interval and immediately when the tab becomes visible again (background
 * tabs throttle or stop timers entirely, so a cashier returning to the screen
 * would otherwise see stale badges until the next tick).
 *
 * The interval and the visibility listener are created exactly once per mount
 * and torn down on unmount — remounts never accumulate duplicate timers, and
 * the offset is fetched only once per mount (not re-fetched per render).
 */
export function useAttentionClock(): { nowMs: number; serverTimeOffsetMs: number } {
  const [tickMs, setTickMs] = useState(() => Date.now());
  const [serverTimeOffsetMs, setServerTimeOffsetMs] = useState(0);

  useEffect(() => {
    let cancelled = false;

    const tick = () => {
      if (!cancelled) setTickMs(Date.now());
    };

    const intervalId = window.setInterval(tick, ATTENTION_REFRESH_INTERVAL_MS);

    const handleVisibilityChange = () => {
      if (document.visibilityState === 'visible') tick();
    };
    document.addEventListener('visibilitychange', handleVisibilityChange);

    fetchServerTimeOffsetMs().then((offset) => {
      if (!cancelled) setServerTimeOffsetMs(offset);
    });

    return () => {
      cancelled = true;
      window.clearInterval(intervalId);
      document.removeEventListener('visibilitychange', handleVisibilityChange);
    };
  }, []);

  return { nowMs: tickMs + serverTimeOffsetMs, serverTimeOffsetMs };
}
