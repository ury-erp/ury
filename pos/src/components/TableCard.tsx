import { type MouseEvent } from 'react';
import { AlertTriangle, Eye, Loader2, Printer, Users } from 'lucide-react';
import { cn } from '@ury/ui';
import { formatInvoiceTime } from '@ury/core';
import type { Table, TableReservation } from '../lib/table-api';
import { Badge } from '@ury/ui';
import { TableShapeIcon } from './TableShapeIcon';
import TableActionsMenu from './TableActionsMenu';
import { formatReservationTime, isReservationLockWindowActive } from '../lib/table-utils';
import { tableNeedsAttention } from '../lib/table-attention';
import { t } from '../i18n';

export const TABLE_STATE_STYLES = {
  available: 'border-emerald-300 bg-emerald-50 text-emerald-900 hover:border-emerald-400',
  occupied: 'border-amber-400 bg-amber-50 text-amber-900',
  reserved: 'border-primary-400 bg-primary-50 text-primary-950 hover:border-primary-500',
} as const;

interface TableCardProps {
  table: Table;
  isReserved?: boolean;
  upcomingReservation?: TableReservation | null;
  activeReservation?: TableReservation | null;
  reservationEnabled?: boolean;
  mergeGroupLabel?: string;
  className?: string;
  menuOpen: boolean;
  onMenuOpenChange: (open: boolean) => void;
  onMerge: () => void;
  onUnmerge: () => void;
  onTransferTable?: () => void;
  onTransferCaptain?: () => void;
  showCaptainTransfer?: boolean;
  onNavigate: () => void;
  onPreview: (event: MouseEvent<HTMLButtonElement>) => void;
  onPrint: (event: MouseEvent<HTMLButtonElement>) => void;
  isPrinting: boolean;
  onReserve?: () => void;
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

const TableCard = ({
  table,
  isReserved = false,
  activeReservation = null,
  reservationEnabled = true,
  mergeGroupLabel,
  className,
  menuOpen,
  onMenuOpenChange,
  onMerge,
  onUnmerge,
  onTransferTable,
  onTransferCaptain,
  showCaptainTransfer = false,
  onNavigate,
  onPreview,
  onPrint,
  isPrinting,
  onReserve,
  attentionThresholdMinutes = null,
  serverTimeOffsetMs = 0,
  nowMs,
}: TableCardProps) => {
  const isOccupied = table.occupied === 1;
  const isLockedByReservation =
    isReserved &&
    !!activeReservation &&
    (activeReservation.is_lock_window_active || isReservationLockWindowActive(activeReservation)) &&
    activeReservation.status === 'Confirmed';

  // When the page supplies `nowMs` it is already server-anchored (device tick
  // plus offset); a standalone card falls back to its own device clock plus
  // whatever offset it was given.
  const attentionNowMs = nowMs ?? Date.now() + serverTimeOffsetMs;
  const needsAttention = tableNeedsAttention(
    table,
    attentionThresholdMinutes,
    attentionNowMs
  );

  return (
    <div
      role={isOccupied ? 'group' : 'button'}
      tabIndex={isOccupied ? -1 : 0}
      onClick={() => {
        if (!isOccupied) {
          onNavigate();
        }
      }}
      className={cn(
        'relative flex min-h-[15.5rem] flex-col rounded-lg border-2 bg-white p-4 transition-colors',
        isOccupied
          ? TABLE_STATE_STYLES.occupied
          : isLockedByReservation
            ? cn(TABLE_STATE_STYLES.reserved, 'cursor-pointer hover:shadow-md')
            : cn(TABLE_STATE_STYLES.available, 'cursor-pointer hover:shadow-md'),
        menuOpen ? 'z-20' : 'z-0',
        className
      )}
    >
      <div className="flex flex-1 flex-col">
        <div className="mb-2 flex items-start justify-between gap-1">
          <div className="flex min-w-0 flex-1 items-start gap-2">
            <div className="mt-1 hidden shrink-0 md:block">
              <TableShapeIcon
                shape={table.table_shape || 'Rectangle'}
                className={cn(
                  'h-5 w-5',
                  isOccupied ? 'text-amber-600' : isLockedByReservation ? 'text-primary-600' : 'text-gray-600'
                )}
              />
            </div>
            <span
              className="min-w-0 flex-1 break-words text-lg font-semibold leading-tight text-gray-900"
              title={mergeGroupLabel ?? table.name}
            >
              {table.name}
            </span>
          </div>
          <div className="-me-2 -mt-1 shrink-0">
            <TableActionsMenu
              table={table}
              isOpen={menuOpen}
              onOpenChange={onMenuOpenChange}
              onMerge={onMerge}
              onUnmerge={onUnmerge}
              onTransferTable={onTransferTable}
              onTransferCaptain={onTransferCaptain}
              showCaptainTransfer={showCaptainTransfer}
              onReserve={reservationEnabled ? onReserve : undefined}
            />
          </div>
        </div>

        <div className="mb-3 flex min-h-6 flex-wrap items-center justify-end gap-1">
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
          {isOccupied ? (
            <>
              <Badge variant="warning" className="whitespace-nowrap">
                {t('tables.occupied')}
              </Badge>
              {isLockedByReservation && (
                <Badge
                  variant="outline"
                  className="whitespace-nowrap text-xs border-primary-200 bg-primary-100 text-primary-800 font-medium"
                >
                  {t('tables.reserved_badge')}
                </Badge>
              )}
            </>
          ) : isLockedByReservation ? (
            <Badge
              variant="outline"
              className="whitespace-nowrap text-xs border-primary-200 bg-primary-100 text-primary-800 font-medium"
            >
              {t('tables.reserved_badge')}
            </Badge>
          ) : (
            <Badge variant="success" className="whitespace-nowrap">
              {t('tables.available')}
            </Badge>
          )}
        </div>

        {mergeGroupLabel && mergeGroupLabel !== table.name && (
          <p className="mb-2 break-words text-xs font-medium text-primary-700" title={mergeGroupLabel}>
            {t('tables.merged_with_list', { tables: mergeGroupLabel })}
          </p>
        )}

        <div className="space-y-2 text-sm text-gray-700">
          <div className="flex flex-col md:flex-row md:items-start md:justify-between md:gap-3">
            <span className="shrink-0 font-medium">{t('tables.room')}</span>
            <span className="min-w-0 break-words md:text-end">{table.restaurant_room}</span>
          </div>
          <div className="flex min-h-[1.25rem] items-center justify-between">
            <span className="font-medium">{t('tables.started_at')}</span>
            <span>{isOccupied ? formatInvoiceTime(table.latest_invoice_time) : '—'}</span>
          </div>
          {typeof table.no_of_seats === 'number' && (
            <div className="flex items-center justify-between">
              <span className="font-medium">{t('tables.seats')}</span>
              <span className="flex items-center gap-1">
                <Users className="h-3 w-3" />
                {table.no_of_seats}
              </span>
            </div>
          )}
          {table.is_take_away === 1 && (
            <Badge variant="pending" className="mt-2">
              {t('pos_ui.take_away')}
            </Badge>
          )}
          {isLockedByReservation && (
            <div className="mt-2 flex items-center gap-1.5 rounded-md border border-primary-200 bg-primary-50 px-2.5 py-1.5 text-xs font-medium text-primary-950">
              <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-primary-600" />
              <span className="truncate">
                {t('tables.reserved_for', { time: formatReservationTime(activeReservation?.reserved_at) })}
              </span>
            </div>
          )}
        </div>
      </div>

      <div
        className={cn(
          'mt-auto flex min-h-[2.75rem] gap-2 border-t pt-3',
          isOccupied ? 'border-amber-200' : 'border-transparent'
        )}
      >
        {isOccupied ? (
          <>
            <button
              onClick={onPreview}
              className="flex flex-1 items-center justify-center gap-2 rounded bg-white py-2 text-xs font-semibold transition hover:bg-amber-100"
            >
              <Eye className="h-3 w-3" />
              {t('pos_ui.preview')}
            </button>
            <button
              onClick={onPrint}
              disabled={isPrinting}
              className="flex flex-1 items-center justify-center gap-2 rounded bg-white py-2 text-xs font-semibold transition hover:bg-amber-100 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {isPrinting ? (
                <>
                  <Loader2 className="h-3 w-3 animate-spin" />
                  {t('pos_ui.printing')}
                </>
              ) : (
                <>
                  <Printer className="h-3 w-3" />
                  {t('pos_ui.print')}
                </>
              )}
            </button>
          </>
        ) : null}
      </div>
    </div>
  );
};

export default TableCard;
