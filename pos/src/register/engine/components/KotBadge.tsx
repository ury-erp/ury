import { useEffect, useMemo, useState } from 'react';
import { Badge } from '@ury/ui';
import { t } from '../../../i18n';
import { getOrderKotStatus, type KotItemState } from '../../../lib/kot-status-api';
import { takeCartSnapshot, usePOSStore } from '../../../store/pos-store';

const KOT_BADGE: Record<KotItemState, { label: string; variant: 'secondary' | 'warning' | 'info' | 'success' }> = {
  QUEUED: { label: 'order.kot_sent', variant: 'secondary' },
  IN_PREPARATION: { label: 'order.kot_preparing', variant: 'warning' },
  READY: { label: 'order.kot_ready', variant: 'info' },
  SERVED: { label: 'order.kot_served', variant: 'success' },
};

const POLL_MS = 15000;

/** Quantity and notes per item code, to tell which items differ from the saved bill. */
const byItem = (lines: { item: string }[]) => {
  const result: Record<string, string> = {};
  for (const line of lines) result[line.item] = (result[line.item] || '') + JSON.stringify(line);
  return result;
};

/**
 * Kitchen state per item code of the saved order. Empty, and not polled, when the profile hides it.
 * Items changed since the last send are left out: the kitchen does not know the change yet.
 */
export function useKotStatus(): Record<string, KotItemState> {
  const orderId = usePOSStore(s => s.orderId);
  const lastModifiedTime = usePOSStore(s => s.lastModifiedTime);
  const hidden = usePOSStore(s => Boolean(s.posProfile?.custom_disable_cart_kot_status));
  const activeOrders = usePOSStore(s => s.activeOrders);
  const savedLines = usePOSStore(s => s.savedInvoice?.snapshot.lines);
  const [status, setStatus] = useState<Record<string, KotItemState>>({});

  useEffect(() => {
    setStatus({});
    if (!orderId || hidden) return;
    let cancelled = false;
    const load = () =>
      getOrderKotStatus(orderId)
        .then(r => !cancelled && setStatus(r.items))
        .catch(() => {});
    load();
    const timer = setInterval(load, POLL_MS);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [orderId, lastModifiedTime, hidden]);

  return useMemo(() => {
    if (!savedLines) return status;
    const now = byItem(takeCartSnapshot({ ...usePOSStore.getState(), activeOrders }).lines);
    const saved = byItem(savedLines);
    return Object.fromEntries(Object.entries(status).filter(([item]) => now[item] === saved[item]));
  }, [status, activeOrders, savedLines]);
}

export function KotBadge({ state, className }: { state?: KotItemState; className?: string }) {
  if (!state) return null;
  return (
    <Badge size="sm" variant={KOT_BADGE[state].variant} className={className} data-testid="kot-status-badge">
      {t(KOT_BADGE[state].label)}
    </Badge>
  );
}
