import { useEffect, useRef, useState } from 'react';
import { AlertTriangle, Users } from 'lucide-react';
import { formatInvoiceTime } from '@ury/core';
import { cn } from '@ury/ui';
import { t } from '../../../i18n';
import type { Table } from '../../../lib/table-api';
import { tableNeedsAttention } from '../../../lib/table-attention';
import { formatMergedTableLabelFromGroup, formatReservationTime, getMergeGroupMembers } from '../../../lib/table-utils';
import type { useReservations, useTableAttention } from '../../engine/useTableActions';

const MIN_W = 112;
const MIN_H = 84;
const PAD = 12;
/** Below this the tiles get too small to tap, so the plan scrolls instead. */
const MIN_SCALE = 0.75;
/** A plan with few tables grows into the space, up to this. */
const MAX_SCALE = 1.8;

// Fewer tables get larger cards; more get denser rows so they stay in view.
const gridClass = (count: number) => {
  if (count <= 8) return 'grid-cols-[repeat(auto-fill,minmax(14rem,1fr))] auto-rows-[minmax(11rem,auto)]';
  if (count <= 20) return 'grid-cols-[repeat(auto-fill,minmax(11rem,1fr))] auto-rows-[minmax(8rem,auto)]';
  return 'grid-cols-[repeat(auto-fill,minmax(8rem,1fr))] auto-rows-[minmax(6rem,auto)]';
};

const STATE_STYLES = {
  free: 'border-emerald-300 bg-emerald-50 text-emerald-900',
  occupied: 'border-amber-400 bg-amber-50 text-amber-900',
  reserved: 'border-primary-400 bg-primary-50 text-primary-950',
} as const;

// Same sizing as the Tables layout view, so a designed plan keeps its proportions.
const size = (table: Table) => {
  const base = Math.max(60, Math.min(250, 60 + (table.no_of_seats ?? 4) * 10));
  const wide = (table.table_shape || 'Rectangle') === 'Rectangle';
  return { width: Math.max(MIN_W, wide ? base * 1.5 : base), height: Math.max(MIN_H, base) };
};

export interface FloorPlanProps {
  tables: Table[];
  selected: string | null;
  disabled: boolean;
  disabledReason?: string;
  reservations: ReturnType<typeof useReservations>;
  attention: ReturnType<typeof useTableAttention>;
  onPick: (table: Table) => void;
}

export function FloorPlan({ tables, selected, disabled, disabledReason, reservations, attention, onPick }: FloorPlanProps) {
  const box = useRef<HTMLDivElement>(null);
  const [view, setView] = useState({ width: 0, height: 0 });

  useEffect(() => {
    const node = box.current;
    if (!node || typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(([entry]) =>
      setView({ width: entry.contentRect.width, height: entry.contentRect.height }));
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  const positioned = tables.some(table => table.layout_x || table.layout_y);
  const placed = tables.map((table, index) => ({
    table,
    x: table.layout_x ?? 100 + (index % 5) * 150,
    y: table.layout_y ?? 100 + Math.floor(index / 5) * 150,
    ...size(table),
  }));
  const minX = Math.min(...placed.map(p => p.x));
  const minY = Math.min(...placed.map(p => p.y));
  const width = Math.max(0, ...placed.map(p => p.x - minX + p.width)) + PAD * 2;
  const height = Math.max(0, ...placed.map(p => p.y - minY + p.height)) + PAD * 2;
  const scale = view.width && view.height
    ? Math.max(MIN_SCALE, Math.min(MAX_SCALE, view.width / width, view.height / height))
    : 1;

  const tile = (table: Table) => {
    const locked = reservations.lockedByTable.has(table.name);
    const reservation = reservations.lockedByTable.get(table.name) ?? reservations.upcomingByTable.get(table.name);
    const occupied = table.occupied === 1;
    const state = occupied ? 'occupied' : locked ? 'reserved' : 'free';
    const members = getMergeGroupMembers(table, tables);
    const late = tableNeedsAttention(table, attention.attentionThresholdMinutes, attention.nowMs);
    return (
      <button
        type="button"
        data-testid={`table-${table.name}`}
        aria-pressed={selected === table.name}
        disabled={disabled}
        title={disabled ? disabledReason : undefined}
        onClick={() => onPick(table)}
        className={cn(
          'flex h-full w-full flex-col items-center justify-center overflow-hidden border-2 p-1 text-center leading-tight',
          'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-600 focus-visible:ring-offset-2 disabled:opacity-50',
          (table.table_shape === 'Circle' && positioned) ? 'rounded-[50%]' : 'rounded-lg',
          STATE_STYLES[state],
          selected === table.name && 'ring-2 ring-primary-600',
        )}
      >
        <span className="flex max-w-full flex-wrap items-center justify-center gap-1">
          <span className="min-w-0 text-base font-semibold [overflow-wrap:anywhere]">{table.name}</span>
          {late && (
            <span
              role="img"
              aria-label={t('tables.attention_badge_label')}
              title={t('tables.attention_badge_tooltip', { minutes: attention.attentionThresholdMinutes ?? 0 })}
              className="flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-red-500 text-[10px] font-bold text-white"
            >
              !
            </span>
          )}
          {typeof table.no_of_seats === 'number' && (
            <span className="flex items-center text-xs">
              <Users className="h-3 w-3" />
              {table.no_of_seats}
            </span>
          )}
        </span>
        <span className="text-xs font-medium">
          {occupied ? t('tables.occupied') : locked ? t('tables.reserved_badge') : t('tables.available')}
          {occupied && table.latest_invoice_time ? ` ${formatInvoiceTime(table.latest_invoice_time)}` : ''}
        </span>
        {reservation && (
          <span className="flex max-w-full items-center gap-1 text-xs">
            <AlertTriangle className="h-3 w-3 shrink-0" />
            <span className="truncate">
              {t('tables.reserved_for', { time: formatReservationTime(reservation.reserved_at) })}
            </span>
          </span>
        )}
        {members.length > 1 && (
          <span className="max-w-full truncate text-xs text-primary-700">
            {formatMergedTableLabelFromGroup(members)}
          </span>
        )}
      </button>
    );
  };

  return (
    <div ref={box} className="min-h-0 flex-1 overflow-auto">
      {positioned ? (
        <div className="relative" data-testid="floor-layout" style={{ width: width * scale, height: height * scale }}>
          {placed.map(p => (
            // Physical left/top: the plan mirrors the real room, also in right-to-left languages.
            <div
              key={p.table.name}
              className="absolute"
              style={{
                left: (p.x - minX + PAD) * scale,
                top: (p.y - minY + PAD) * scale,
                width: p.width * scale,
                height: p.height * scale,
              }}
            >
              {tile(p.table)}
            </div>
          ))}
        </div>
      ) : (
        <div className={cn('grid gap-3 p-3', gridClass(tables.length))}>
          {tables.map(table => (
            <div key={table.name}>{tile(table)}</div>
          ))}
        </div>
      )}
    </div>
  );
}
