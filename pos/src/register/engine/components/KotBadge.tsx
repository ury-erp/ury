import { useEffect, useState } from 'react';
import { Badge } from '@ury/ui';
import { t } from '../../../i18n';
import { getOrderKotStatus, type KotItemState } from '../../../lib/kot-status-api';
import { usePOSStore } from '../../../store/pos-store';

const KOT_BADGE: Record<KotItemState, { label: string; variant: 'cancelled' | 'warning' | 'info' | 'success' }> = {
  QUEUED: { label: 'order.kot_sent', variant: 'cancelled' },
  IN_PREPARATION: { label: 'order.kot_preparing', variant: 'warning' },
  READY: { label: 'order.kot_ready', variant: 'info' },
  SERVED: { label: 'order.kot_served', variant: 'success' },
};

const POLL_MS = 15000;

/** Kitchen state per item code of the saved order. Empty, and not polled, when the profile hides it. */
export function useKotStatus(): Record<string, KotItemState> {
  const orderId = usePOSStore(s => s.orderId);
  const lastModifiedTime = usePOSStore(s => s.lastModifiedTime);
  const hidden = usePOSStore(s => Boolean(s.posProfile?.custom_disable_cart_kot_status));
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

  return status;
}

export function KotBadge({ state, className }: { state?: KotItemState; className?: string }) {
  if (!state) return null;
  return (
    <Badge size="sm" variant={KOT_BADGE[state].variant} className={className} data-testid="kot-status-badge">
      {t(KOT_BADGE[state].label)}
    </Badge>
  );
}
