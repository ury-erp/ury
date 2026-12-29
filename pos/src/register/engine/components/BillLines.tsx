import { useState, type ReactNode } from 'react';
import { Clock, Edit, MessageSquare, Minus, Plus, Trash2 } from 'lucide-react';
import { Button, Input, cn, showToast } from '@ury/ui';
import { formatCurrency } from '@ury/core';
import ProductDialog from '../../../components/ProductDialog';
import { t } from '../../../i18n';
import { isCartLocked, setFireLater, usePOSStore, type OrderItem } from '../../../store/pos-store';
import { LineNoteDialog } from '../gaps/LineNoteDialog';
import type { BillActions } from '../useBillActions';
import { useSendOrder } from '../useSendOrder';
import { KotBadge, useKotStatus } from './KotBadge';

const round3 = (value: number) => Math.round(value * 1000) / 1000;

const lineTotal = (line: OrderItem) =>
  ((line.selectedVariant?.price || line.price)
    + (line.selectedAddons?.reduce((sum, addon) => sum + addon.price, 0) || 0)) * line.quantity;

function QtyInput({ line, disabled, onCommit }: { line: OrderItem; disabled: boolean; onCommit: (qty: number) => void }) {
  const [draft, setDraft] = useState<string | null>(null);
  const commit = () => {
    if (draft === null) return;
    const value = Number(draft);
    setDraft(null);
    if (draft.trim() && Number.isFinite(value) && value >= 0) onCommit(round3(value));
  };
  return (
    <Input
      type="number"
      inputMode="decimal"
      min={0}
      step="any"
      aria-label={t('bill_lines.quantity', { item: line.name })}
      className="h-11 w-16 px-1 text-center tabular-nums"
      value={draft ?? String(line.quantity)}
      disabled={disabled}
      onChange={event => setDraft(event.target.value)}
      onBlur={commit}
      onKeyDown={event => {
        if (event.key === 'Enter') commit();
        if (event.key === 'Escape') setDraft(null);
      }}
    />
  );
}

export interface BillLinesProps {
  className?: string;
  lineClassName?: string;
  disabled?: boolean;
  /** `uniqueId` of the highlighted line, for keyboard use. */
  selectedKey?: string | null;
  onSelect?: (uniqueId: string) => void;
  /** Units that can still be added (`useMenu().headroom`); undefined means no limit. */
  headroom?: (line: OrderItem) => number | undefined;
  /** When allowed, minus on a saved row reduces it on the server and raises the cancel-KOT. */
  reduce?: Pick<BillActions, 'reduceQty' | 'reducingItemKey'>;
  /** Shown for an empty cart. */
  empty?: ReactNode;
}

/** The cart's lines with quantity, note, options and remove controls. */
export function BillLines({
  className, lineClassName, disabled, selectedKey, onSelect, headroom, reduce, empty = null,
}: BillLinesProps) {
  const activeOrders = usePOSStore(s => s.activeOrders);
  const locked = usePOSStore(isCartLocked);
  const loading = usePOSStore(s => s.orderLoading);
  const { send, isSending } = useSendOrder();
  const kot = useKotStatus();
  const [editing, setEditing] = useState<OrderItem | null>(null);
  const [noting, setNoting] = useState<OrderItem | null>(null);
  const isDisabled = Boolean(disabled) || locked || loading || isSending;

  // qty 0 rows are fully reduced lines the server keeps.
  const lines = activeOrders.filter(line => line.quantity > 0);

  const setQuantity = (line: OrderItem, quantity: number) => {
    const state = usePOSStore.getState();
    if (quantity <= 0) {
      state.removeFromOrder(line.uniqueId!);
      return;
    }
    if (!state.validateQuantity(quantity)) {
      showToast.error(t('errors.max_quantity_reached'));
      return;
    }
    const left = headroom?.(line);
    if (left !== undefined && quantity - line.quantity > left) {
      showToast.error(t('cart.insufficient_capacity'));
      return;
    }
    state.updateQuantity(line.uniqueId!, quantity);
  };

  const decrease = (line: OrderItem) => {
    if (reduce?.reduceQty.allowed && line.invoiceItemName) {
      reduce.reduceQty.run({ name: line.invoiceItemName, item_name: line.name, qty: line.quantity });
      return;
    }
    setQuantity(line, Math.max(0, round3(line.quantity - 1)));
  };

  const edit = (line: OrderItem) => {
    usePOSStore.getState().setSelectedItem({ ...line });
    setEditing(line);
  };

  const fireNow = (line: OrderItem) => {
    setFireLater(line.uniqueId!, false);
    // A sent order goes to the kitchen at once; a new one includes the line when it is sent.
    if (usePOSStore.getState().isUpdatingOrder) void send({ keepOpen: true });
  };

  if (lines.length === 0) return <>{empty}</>;

  return (
    <div className={cn('flex flex-col', className)}>
      {lines.map(line => {
        const left = headroom?.(line);
        const atCapacity = left !== undefined && left <= 0;
        const reducing = Boolean(line.invoiceItemName) && reduce?.reducingItemKey === line.invoiceItemName;
        const selected = selectedKey === line.uniqueId;
        return (
          <div
            key={line.uniqueId}
            data-testid="bill-line"
            aria-current={selected || undefined}
            onClick={() => onSelect?.(line.uniqueId!)}
            className={cn('flex flex-col gap-2 border-b border-border p-2', selected && 'bg-primary-50', lineClassName)}
          >
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-medium text-gray-900">{line.name}</span>
                  {line.fireLater
                    ? <span className="rounded bg-amber-100 px-1.5 text-xs font-medium text-amber-800">{t('register_extras.later')}</span>
                    : <KotBadge state={kot[line.item]} />}
                </div>
                {line.selectedVariant && <p className="text-sm text-gray-600">{line.selectedVariant.name}</p>}
                {line.selectedAddons && line.selectedAddons.length > 0 && (
                  <p className="text-sm text-gray-500">{line.selectedAddons.map(addon => addon.name).join(', ')}</p>
                )}
                {line.comment && <p className="text-sm italic text-gray-500">{line.comment}</p>}
              </div>
              <span className="text-sm font-semibold tabular-nums">{formatCurrency(lineTotal(line))}</span>
            </div>
            <div className="flex flex-wrap items-center gap-1">
              <Button
                variant="outline"
                size="icon"
                aria-label={t('bill_lines.decrease', { item: line.name })}
                disabled={isDisabled || reducing}
                onClick={() => decrease(line)}
              >
                <Minus className="h-4 w-4" />
              </Button>
              <QtyInput line={line} disabled={isDisabled} onCommit={qty => setQuantity(line, qty)} />
              <Button
                variant="outline"
                size="icon"
                aria-label={t('bill_lines.increase', { item: line.name })}
                title={atCapacity ? t('cart.insufficient_capacity') : undefined}
                disabled={isDisabled || atCapacity}
                onClick={() => setQuantity(line, round3(line.quantity + 1))}
              >
                <Plus className="h-4 w-4" />
              </Button>
              {line.fireLater && (
                <Button variant="outline" className="h-11" disabled={isDisabled} onClick={() => fireNow(line)}>
                  {t('register_extras.fire_now')}
                </Button>
              )}
              <div className="ms-auto flex gap-1">
                {!line.invoiceItemName && !line.fireLater && (
                  <Button
                    variant="ghost"
                    size="icon"
                    aria-label={t('register_extras.fire_later', { item: line.name })}
                    title={t('register_extras.fire_later', { item: line.name })}
                    disabled={isDisabled}
                    onClick={() => setFireLater(line.uniqueId!, true)}
                  >
                    <Clock className="h-4 w-4" />
                  </Button>
                )}
                <Button
                  variant="ghost"
                  size="icon"
                  aria-label={t('bill_lines.note', { item: line.name })}
                  disabled={isDisabled}
                  onClick={() => setNoting(line)}
                >
                  <MessageSquare className={cn('h-4 w-4', line.comment && 'text-blue-600')} />
                </Button>
                <Button
                  variant="ghost"
                  size="icon"
                  aria-label={t('bill_lines.edit', { item: line.name })}
                  disabled={isDisabled}
                  onClick={() => edit(line)}
                >
                  <Edit className="h-4 w-4" />
                </Button>
                <Button
                  variant="ghost"
                  size="icon"
                  className="text-red-500 hover:text-red-600"
                  aria-label={t('bill_lines.remove', { item: line.name })}
                  disabled={isDisabled && !(locked && line.fireLater)}
                  onClick={() => usePOSStore.getState().removeFromOrder(line.uniqueId!)}
                >
                  <Trash2 className="h-4 w-4" />
                </Button>
              </div>
            </div>
          </div>
        );
      })}

      {editing && (
        <ProductDialog
          onClose={() => {
            setEditing(null);
            usePOSStore.getState().setSelectedItem(null);
          }}
          editMode
          initialVariant={editing.selectedVariant}
          initialAddons={editing.selectedAddons}
          initialQuantity={editing.quantity}
          itemToReplace={editing}
        />
      )}
      {noting && (
        <LineNoteDialog
          initialNote={noting.comment || ''}
          onSave={note => usePOSStore.getState().updateItemComment(noting.uniqueId!, note)}
          onClose={() => setNoting(null)}
        />
      )}
    </div>
  );
}
