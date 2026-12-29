import { useEffect, useMemo, useState } from 'react';
import { linesToSend } from './gaps/fire-later';
import { usePOSStore } from '../../store/pos-store';
import { previewOrderTotals, type PreviewRequest, type PreviewTotals } from '../../lib/register-api';

export const PREVIEW_DEBOUNCE_MS = 400;

export interface TotalsPreview {
  netTotal: number;
  taxes: PreviewTotals['taxes'];
  totalTaxes: number;
  /** What the server would charge; the sum before tax while `isEstimate`. */
  total: number;
  grandTotal: number;
  roundedTotal: number;
  /** True until the server has answered for this exact cart: label `total` "before tax". */
  isEstimate: boolean;
  isLoading: boolean;
}

/** Server totals for the cart, before any discount. */
export function useTotalsPreview({ enabled = true }: { enabled?: boolean } = {}): TotalsPreview {
  const posProfile = usePOSStore((s) => s.posProfile);
  const cart = usePOSStore((s) => s.activeOrders);
  const lines = useMemo(() => linesToSend(cart), [cart]);
  const getItemPrice = usePOSStore((s) => s.getItemPrice);
  const orderType = usePOSStore((s) => s.selectedOrderType);
  const table = usePOSStore((s) => s.selectedTable);
  const room = usePOSStore((s) => s.selectedRoom);
  const customer = usePOSStore((s) => s.selectedCustomer);
  const aggregator = usePOSStore((s) => s.selectedAggregator);
  const isUpdating = usePOSStore((s) => s.isUpdatingOrder);
  const originalOrderType = usePOSStore((s) => s.originalOrderType);

  // Same fields as a send, so the preview prices what would be sent.
  const request = useMemo<PreviewRequest | null>(() => {
    const isAggregator = orderType === 'Aggregators';
    if (!posProfile || lines.length === 0 || (isAggregator && !aggregator?.customer)) return null;
    const leftDineIn = isUpdating && orderType !== 'Dine In' && orderType !== originalOrderType;
    return {
      pos_profile: posProfile.name,
      items: lines.map((line) => ({
        item: line.id,
        item_name: line.name,
        qty: line.quantity,
        comment: line.comment || undefined,
        reservation_line_key: line.reservationLineKey || line.uniqueId,
      })),
      order_type: orderType,
      table: (leftDineIn ? null : table) || undefined,
      room: (leftDineIn ? null : room) || undefined,
      customer: (isAggregator ? aggregator?.customer : customer?.id) || undefined,
      aggregator_id: isAggregator ? aggregator?.customer : undefined,
    };
  }, [posProfile, lines, orderType, table, room, customer, aggregator, isUpdating, originalOrderType]);

  const key = enabled && request ? JSON.stringify(request) : '';
  const [answer, setAnswer] = useState<{ key: string; totals: PreviewTotals | null } | null>(null);

  useEffect(() => {
    if (!key) return;
    let stale = false;
    const timer = setTimeout(() => {
      previewOrderTotals(JSON.parse(key))
        .then((totals) => !stale && setAnswer({ key, totals }))
        .catch((error) => {
          console.error('Failed to preview totals:', error);
          if (!stale) setAnswer({ key, totals: null });
        });
    }, PREVIEW_DEBOUNCE_MS);
    return () => {
      stale = true;
      clearTimeout(timer);
    };
  }, [key]);

  const current = key && answer?.key === key ? answer : null;

  if (current?.totals) {
    const totals = current.totals;
    return {
      netTotal: totals.net_total,
      taxes: totals.taxes,
      totalTaxes: totals.total_taxes,
      total: posProfile?.disable_rounded_total ? totals.grand_total : totals.rounded_total || totals.grand_total,
      grandTotal: totals.grand_total,
      roundedTotal: totals.rounded_total,
      isEstimate: false,
      isLoading: false,
    };
  }

  const subtotal = lines.reduce((sum, line) => sum + getItemPrice(line) * line.quantity, 0);
  return {
    netTotal: subtotal,
    taxes: [],
    totalTaxes: 0,
    total: subtotal,
    grandTotal: subtotal,
    roundedTotal: subtotal,
    isEstimate: lines.length > 0,
    isLoading: Boolean(key) && !current,
  };
}
