import { Lock, User, Users } from 'lucide-react';
import { cn } from '@ury/ui';
import { Badge } from '@ury/ui';
import { formatCurrency } from '@ury/core';
import type { Table } from '../../lib/table-api';
import type { ActiveTableOrder } from '../lib/captain-table-api';
import { minutesSinceBareTime, tableNeedsAttention } from '../../lib/table-attention';
import { t } from '../../i18n';

export type CaptainTableOwnership = 'free' | 'mine' | 'other' | 'occupied-unknown';

export interface CaptainTableCardProps {
  table: Table;
  order?: ActiveTableOrder;
  ownership: CaptainTableOwnership;
  ownerName?: string;
  /** Names of other tables merged into this one's cluster (excludes `table.name` itself). */
  mergePartners?: string[];
  onTap: () => void;
  /**
   * Per-branch attention threshold in minutes, from the cached POS Profile's
   * `tableAttention`. `null`/omitted disables the badge entirely.
   */
  attentionThresholdMinutes?: number | null;
  /**
   * `serverNow - Date.now()` from a one-shot server-time fetch, so elapsed
   * math lines up with `latest_invoice_time`'s site timezone. Defaults to 0
   * (device clock) when unavailable.
   */
  serverTimeOffsetMs?: number;
  /**
   * Server-anchored current time in ms, re-ticked by the page at least every
   * 30 s and on visibility resume. Falls back to the device clock at render
   * time when omitted.
   */
  nowMs?: number;
}

/**
 * Compact elapsed label for an occupied table card ("just now", "12m",
 * "1h 30m"). Minutes come from `minutesSinceBareTime`, which anchors the
 * bare "HH:MM:SS" Frappe `Time` value to today — `new Date("16:45:26")` is
 * invalid ISO, so the previous direct parse silently rendered nothing.
 */
const formatElapsedMinutes = (minutes: number | null): string | null => {
  if (minutes === null) return null;
  if (minutes < 1) return 'just now';
  if (minutes < 60) return `${minutes}m`;
  const hours = Math.floor(minutes / 60);
  const remainder = minutes % 60;
  return remainder ? `${hours}h ${remainder}m` : `${hours}h`;
};

/**
 * Large, touch-friendly table card for the Captain's mobile "Tables" home
 * screen. Deliberately no cashier-oriented chrome (no print/preview/payment
 * affordances) — a card here only communicates status and is a single tap
 * target, per PLAN.md §5/§6.
 *
 * Visual states implemented: Free, Mine, Occupied-by-another-Captain,
 * Billed/locked, Merged, and the attention "!" badge (legacy urypos parity:
 * any occupied table — billed-but-still-occupied ones included — whose bill
 * has been open at least the POS Profile's `tableAttention` minutes). The
 * badge only marks the card; it never recolors it, and its timer/parser live
 * in `table-attention.ts`, re-ticked by the page.
 */
const CaptainTableCard = ({
  table,
  order,
  ownership,
  ownerName,
  mergePartners,
  onTap,
  attentionThresholdMinutes = null,
  serverTimeOffsetMs = 0,
  nowMs,
}: CaptainTableCardProps) => {
  const isOccupied = table.occupied === 1;
  const isBilled = Boolean(order?.invoicePrinted);
  const hasMergePartners = Boolean(mergePartners && mergePartners.length > 0);

  // When the page supplies `nowMs` it is already server-anchored (device tick
  // plus offset); a standalone card falls back to its own device clock plus
  // whatever offset it was given.
  const attentionNowMs = nowMs ?? Date.now() + serverTimeOffsetMs;
  const elapsed = isOccupied
    ? formatElapsedMinutes(minutesSinceBareTime(table.latest_invoice_time, attentionNowMs))
    : null;
  const needsAttention = tableNeedsAttention(table, attentionThresholdMinutes, attentionNowMs);

  const colorClasses = isBilled
    ? 'border-slate-400 bg-slate-100 text-slate-900'
    : ownership === 'mine'
      ? 'border-sky-400 bg-sky-50 text-sky-900'
      : ownership === 'free'
        ? 'border-emerald-300 bg-emerald-50 text-emerald-900'
        : 'border-amber-400 bg-amber-50 text-amber-900';

  const statusLabel = isBilled
    ? 'Billed'
    : ownership === 'mine'
      ? 'Mine'
      : ownership === 'free'
        ? 'Free'
        : ownerName
          ? ownerName
          : 'Occupied';

  const statusBadgeVariant = isBilled
    ? 'secondary'
    : ownership === 'mine'
      ? 'info'
      : ownership === 'free'
        ? 'success'
        : 'warning';

  return (
    <button
      type="button"
      onClick={onTap}
      className={cn(
        'flex min-h-[7.5rem] flex-col items-stretch rounded-xl border-2 p-3 text-left transition-all active:scale-[0.98]',
        colorClasses
      )}
    >
      <div className="flex items-start justify-between gap-2">
        <span className="min-w-0 break-words text-lg font-bold" title={table.name}>
          {table.name}
        </span>
        <div className="flex shrink-0 items-center gap-1">
          {needsAttention && (
            <span
              role="img"
              aria-label={t('tables.attention_badge_label')}
              title={t('tables.attention_badge_tooltip', { minutes: attentionThresholdMinutes ?? 0 })}
              className="flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-red-500 text-[10px] font-bold leading-none text-white"
            >
              !
            </span>
          )}
          {isBilled && <Lock className="h-4 w-4 shrink-0" aria-label={t('captain.billed_locked')} />}
        </div>
      </div>

      {hasMergePartners && (
        <span
          className="mt-0.5 break-words text-xs font-medium opacity-80"
          title={`Merged with ${mergePartners!.join(', ')}`}
        >
          + {mergePartners!.join(', ')}
        </span>
      )}

      <div className="mt-2 flex flex-1 flex-col justify-end gap-1.5">
        <Badge variant={statusBadgeVariant} size="sm" className="w-fit truncate max-w-full">
          {statusLabel}
        </Badge>

        {isOccupied && ownership !== 'mine' && ownerName && (
          <span className="flex items-center gap-1 truncate text-xs font-medium opacity-80">
            <User className="h-3 w-3 shrink-0" />
            {ownerName}
          </span>
        )}

        {isOccupied && (elapsed || typeof order?.grandTotal === 'number') && (
          <div className="flex items-center justify-between text-xs font-medium opacity-80">
            <span>{elapsed ?? '—'}</span>
            {typeof order?.grandTotal === 'number' && (
              <span>{formatCurrency(order.grandTotal)}</span>
            )}
          </div>
        )}

        {typeof table.no_of_seats === 'number' && (
          <span className="flex items-center gap-1 text-xs opacity-70">
            <Users className="h-3 w-3" />
            {table.no_of_seats}
          </span>
        )}
      </div>
    </button>
  );
};

export default CaptainTableCard;
