import { call } from '@ury/core'

/**
 * Table attention-time math shared by the Tables grid and its table card.
 *
 * `URY Table.latest_invoice_time` is declared as a Frappe `Time` field (a bare
 * "HH:MM:SS(.ffffff)" string), but server code paths also write
 * `invoice.creation` into it, i.e. a full "YYYY-MM-DD HH:MM:SS" datetime. Both
 * shapes are accepted here: datetimes keep their date component, bare times are
 * anchored to "today" so an elapsed duration can be derived from them at all
 * (mirrors the POS captain table card).
 *
 * Elapsed minutes are always measured against a caller-supplied `nowMs` that
 * the Tables page anchors to the SITE's clock via
 * `ury.ury.api.ury_server_time.get_server_time` — `latest_invoice_time` is
 * written in the site's timezone, and the viewing device's own clock can be a
 * different timezone or simply wrong.
 */

/** Elapsed/attention clock tick for the Tables screen: updates at least every 30 s. */
export const ATTENTION_CLOCK_MS = 30_000

const SERVER_TIME_ENDPOINT = 'ury.ury.api.ury_server_time.get_server_time'

/**
 * POS Profile `table_attention_time` threshold, exposed by `getPosProfile` as
 * `tableAttention`. Positive minutes only — `0`/missing/invalid means the
 * feature is unconfigured and no badge ever renders.
 */
export function resolveAttentionThresholdMinutes(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) && value > 0 ? value : null
}

/** Whole minutes between a table time and `nowMs`, clamped at 0; `null` when unparseable. */
export function minutesSinceTableTime(time: string | null | undefined, nowMs: number): number | null {
  if (!time) return null
  const startedMs = tableTimeToMs(time, nowMs)
  if (startedMs === null) return null
  return Math.max(0, Math.round((nowMs - startedMs) / 60000))
}

function tableTimeToMs(time: string, nowMs: number): number | null {
  // Full ISO 8601 datetime (with 'T'): defer to the standard Date parser so
  // offset-less values stay local wall-clock and 'Z'/offset values stay
  // absolute instants.
  if (/^\d{4}-\d{2}-\d{2}T/.test(time)) {
    const parsed = new Date(time).getTime()
    return Number.isNaN(parsed) ? null : parsed
  }

  const datetime = /^(\d{4})-(\d{2})-(\d{2}) (\d{1,2}):(\d{2}):(\d{2})/.exec(time)
  if (datetime) {
    const [, year, month, day, hours, minutes, seconds] = datetime
    // Parse as local wall-clock components (same convention as `setHours`
    // below) instead of `new Date(string)`, whose timezone rules for
    // non-ISO "YYYY-MM-DD HH:MM:SS" strings are implementation-defined.
    const parsed = new Date(
      Number(year),
      Number(month) - 1,
      Number(day),
      Number(hours),
      Number(minutes),
      Number(seconds)
    ).getTime()
    return Number.isNaN(parsed) ? null : parsed
  }

  const bareTime = /^(\d{1,2}):(\d{2}):(\d{2})/.exec(time)
  if (bareTime) {
    const [, hours, minutes, seconds] = bareTime
    const started = new Date(nowMs)
    started.setHours(Number(hours), Number(minutes), Number(seconds), 0)
    const parsed = started.getTime()
    return Number.isNaN(parsed) ? null : parsed
  }

  return null
}

/** Compact elapsed label used on occupied table cards ("just now", "12m", "1h 30m"). */
export function formatElapsedMinutes(minutes: number | null): string | null {
  if (minutes === null) return null
  if (minutes < 1) return 'just now'
  if (minutes < 60) return `${minutes}m`
  const hours = Math.floor(minutes / 60)
  const remainder = minutes % 60
  return remainder ? `${hours}h ${remainder}m` : `${hours}h`
}

/**
 * `serverNow - Date.now()` from the existing server-time endpoint (the same
 * one the POS Closing Entry clock-integrity check uses). Safe fallback: `0`,
 * i.e. trust the device's own clock, when the endpoint fails or returns an
 * unparseable value — worst case is pre-existing skew, not a broken screen.
 */
export async function fetchServerTimeOffsetMs(): Promise<number> {
  try {
    const response = await call.get<{ message: string }>(SERVER_TIME_ENDPOINT)
    const serverNow = response?.message ? new Date(response.message).getTime() : NaN
    return Number.isNaN(serverNow) ? 0 : serverNow - Date.now()
  } catch {
    return 0
  }
}
