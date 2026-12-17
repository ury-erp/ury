import { AlertCircle, Lock, User, Users } from 'lucide-react'
import { cn, Badge, TableActionsMenu, type TableActionsMenuLabels } from '@ury/ui'
import { formatCurrency } from '@ury/core'
import type { Table } from '../lib/table-api'
import type { ActiveTableOrder } from '../lib/captain-table-api'
import { formatElapsedMinutes, minutesSinceTableTime, resolveAttentionThresholdMinutes } from '../lib/table-attention'

export type CaptainTableOwnership = 'free' | 'mine' | 'other' | 'occupied-unknown'

export interface CaptainTableCardProps {
  table: Table
  order?: ActiveTableOrder
  ownership: CaptainTableOwnership
  ownerName?: string
  /** Names of other tables merged into this one's cluster (excludes `table.name` itself). */
  mergePartners?: string[]
  onTap: () => void
  /** Per-branch attention threshold in minutes from the cached POS Profile (`posProfile.tableAttention`). Positive minutes only — anything else renders no badge. */
  attentionThresholdMinutes?: number | null
  /** Server-anchored "now" (epoch ms) for elapsed-time math; falls back to the device clock while unset. */
  serverNowMs?: number
  menuOpen?: boolean
  onMenuOpenChange?: (open: boolean) => void
  onMerge?: () => void
  onUnmerge?: () => void
  onTransferTable?: () => void
  onTransferCaptain?: () => void
  showCaptainTransfer?: boolean
  canUnmerge?: boolean
  menuLabels?: TableActionsMenuLabels
  /** Set when the last bill print for this table failed; shows an error icon. */
  printError?: string | null
  onShowPrintError?: () => void
}

const DEFAULT_MENU_LABELS: TableActionsMenuLabels = {
  tableActions: 'Table actions',
  mergeTables: 'Merge tables',
  unmergeTables: 'Unmerge tables',
  transferTable: 'Transfer table',
  transferCaptain: 'Transfer captain',
}

/**
 * Large, touch-friendly table card for the Captain's mobile "Tables" home
 * screen. Sized for ~44px+ tap targets and readable labels, aligned with POS
 * `TableCard` status coloring (free / mine / other / billed) without cashier
 * chrome. Optional rows stay reserved so free and occupied cards share height.
 * The attention badge only marks occupied tables past the configured
 * threshold — it never recolors the card itself.
 */
const CaptainTableCard = ({
  table,
  order,
  ownership,
  ownerName,
  mergePartners,
  onTap,
  attentionThresholdMinutes,
  serverNowMs,
  menuOpen = false,
  onMenuOpenChange,
  onMerge,
  onUnmerge,
  onTransferTable,
  onTransferCaptain,
  showCaptainTransfer = false,
  canUnmerge = false,
  menuLabels = DEFAULT_MENU_LABELS,
  printError,
  onShowPrintError,
}: CaptainTableCardProps) => {
  const isOccupied = table.occupied === 1
  const isAvailable = table.occupied === 0
  const isBilled = Boolean(order?.invoicePrinted)
  const hasMergePartners = Boolean(mergePartners && mergePartners.length > 0)
  const minutesOpen = isOccupied
    ? minutesSinceTableTime(table.latest_invoice_time, serverNowMs ?? Date.now())
    : null
  const elapsed = formatElapsedMinutes(minutesOpen)
  const attentionMinutes = resolveAttentionThresholdMinutes(attentionThresholdMinutes)
  const needsAttention =
    isOccupied && attentionMinutes !== null && minutesOpen !== null && minutesOpen >= attentionMinutes
  const attentionLabel = `Needs attention — open ${elapsed}`
  const showOwner = isOccupied && ownership !== 'mine' && Boolean(ownerName)
  const showMenu = Boolean(onMenuOpenChange)

  const colorClasses = isBilled
    ? 'border-slate-400 bg-slate-100 text-slate-900'
    : ownership === 'mine'
      ? 'border-sky-400 bg-sky-50 text-sky-900'
      : ownership === 'free'
        ? 'border-emerald-300 bg-emerald-50 text-emerald-900'
        : 'border-amber-400 bg-amber-50 text-amber-900'

  const statusLabel = isBilled
    ? 'Billed'
    : ownership === 'mine'
      ? 'Mine'
      : ownership === 'free'
        ? 'Free'
        : 'Occupied'

  const statusBadgeVariant = isBilled
    ? 'secondary'
    : ownership === 'mine'
      ? 'info'
      : ownership === 'free'
        ? 'success'
        : 'warning'

  return (
    <div
      role="button"
      tabIndex={0}
      aria-label={table.name}
      onClick={onTap}
      onKeyDown={(event) => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault()
          onTap()
        }
      }}
      className={cn(
        'relative flex w-full min-h-[11.5rem] flex-col items-stretch rounded-xl border-2 p-4 text-left transition-all active:scale-[0.98]',
        colorClasses,
        menuOpen ? 'z-20' : 'z-0'
      )}
    >
      <div className="flex items-start justify-between gap-1">
        <span
          className="min-w-0 flex-1 break-words text-lg font-bold leading-tight tracking-tight"
          title={table.name}
        >
          {table.name}
        </span>
        {showMenu && onMenuOpenChange && (
          <div className="-me-2 -mt-1 shrink-0">
            <TableActionsMenu
              isOpen={menuOpen}
              onOpenChange={onMenuOpenChange}
              isAvailable={isAvailable}
              isOccupied={isOccupied}
              canUnmerge={canUnmerge}
              onMerge={onMerge}
              onUnmerge={onUnmerge}
              onTransferTable={onTransferTable}
              onTransferCaptain={onTransferCaptain}
              showCaptainTransfer={showCaptainTransfer}
              labels={menuLabels}
            />
          </div>
        )}
      </div>

      <p
        className={cn(
          'mt-1 min-h-[1.25rem] break-words text-sm font-medium opacity-80',
          hasMergePartners ? undefined : 'invisible'
        )}
        title={hasMergePartners ? `Merged with ${mergePartners!.join(', ')}` : undefined}
      >
        {hasMergePartners ? `+ ${mergePartners!.join(', ')}` : '\u00a0'}
      </p>

      <div className="mt-3 flex flex-1 flex-col justify-end gap-2">
        <div className="flex min-h-6 items-center justify-between gap-2">
          <Badge
            variant={statusBadgeVariant}
            size="sm"
            className="min-w-0 w-fit max-w-full truncate text-xs"
          >
            {statusLabel}
          </Badge>
          <div className="flex shrink-0 items-center gap-1">
            {needsAttention && (
              <span
                role="img"
                aria-label={attentionLabel}
                title={attentionLabel}
                className="flex h-5 w-5 shrink-0 select-none items-center justify-center rounded-full bg-red-600 text-[11px] font-bold leading-none text-white"
              >
                !
              </span>
            )}
            {printError && (
              <button
                type="button"
                aria-label="Bill print failed. Show error"
                title="Bill print failed"
                onClick={(event) => {
                  event.stopPropagation()
                  onShowPrintError?.()
                }}
                onKeyDown={(event) => event.stopPropagation()}
                className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-red-600"
              >
                <AlertCircle className="h-5 w-5" />
              </button>
            )}
            {isBilled && <Lock className="h-5 w-5 shrink-0" aria-label="Billed / locked" />}
          </div>
        </div>

        <span
          className={cn(
            'flex min-h-[1.25rem] items-center gap-1.5 truncate text-sm font-medium opacity-80',
            showOwner ? undefined : 'invisible'
          )}
        >
          <User className="h-3.5 w-3.5 shrink-0" />
          {showOwner ? ownerName : '\u00a0'}
        </span>

        <div className="flex min-h-[1.25rem] items-center justify-between text-sm font-semibold opacity-90">
          <span>{isOccupied && elapsed ? elapsed : '—'}</span>
          <span>
            {isOccupied && typeof order?.grandTotal === 'number'
              ? formatCurrency(order.grandTotal)
              : '\u00a0'}
          </span>
        </div>

        {typeof table.no_of_seats === 'number' && (
          <span className="flex items-center gap-1.5 text-sm opacity-70">
            <Users className="h-3.5 w-3.5" />
            {table.no_of_seats}
          </span>
        )}
      </div>
    </div>
  )
}

export default CaptainTableCard
