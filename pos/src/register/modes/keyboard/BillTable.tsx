import { useState } from 'react';
import { Clock, Edit, MessageSquare, Minus, Plus, Trash2 } from 'lucide-react';
import { formatCurrency } from '@ury/core';
import { Button, Input, cn } from '@ury/ui';
import { t } from '../../../i18n';
import { usePOSStore, type OrderItem } from '../../../store/pos-store';
import { KotBadge, useKotStatus } from '../../engine/components/KotBadge';
import type { useLineActions } from '../../engine/useLineActions';

const lineTotal = (line: OrderItem) =>
  ((line.selectedVariant?.price || line.price)
    + (line.selectedAddons?.reduce((sum, addon) => sum + addon.price, 0) || 0)) * line.quantity;

function QtyInput({ line, disabled, onCommit }: { line: OrderItem; disabled: boolean; onCommit: (qty: number) => void }) {
  const [draft, setDraft] = useState<string | null>(null);
  const commit = () => {
    if (draft === null) return;
    const value = Number(draft);
    setDraft(null);
    if (draft.trim() && Number.isFinite(value) && value >= 0) onCommit(value);
  };
  return (
    <Input
      type="number"
      inputMode="decimal"
      min={0}
      step="any"
      aria-label={t('bill_lines.quantity', { item: line.name })}
      className="h-11 w-14 px-1 text-center tabular-nums"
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

export interface BillTableProps {
  lines: OrderItem[];
  selectedKey?: string;
  actions: ReturnType<typeof useLineActions>;
  onSelect: (uniqueId: string) => void;
  onNote: (line: OrderItem) => void;
  onEdit: (line: OrderItem) => void;
}

/** The bill as a table; the selected and held-back lines show their controls underneath. */
export function BillTable({ lines, selectedKey, actions, onSelect, onNote, onEdit }: BillTableProps) {
  const kot = useKotStatus();
  const { locked, disabled } = actions;

  return (
    <table className="w-full border-collapse text-sm">
      <thead className="sticky top-0 z-10 bg-gray-100 text-xs uppercase text-gray-600">
        <tr>
          <th scope="col" className="px-2 py-2 text-start font-semibold">{t('register_keys.col_item')}</th>
          <th scope="col" className="px-1 py-2 text-center font-semibold">{t('register_keys.col_qty')}</th>
          <th scope="col" className="px-2 py-2 text-end font-semibold">{t('register_keys.col_amount')}</th>
        </tr>
      </thead>
      {lines.map(line => {
        const selected = selectedKey === line.uniqueId;
        const atCapacity = actions.atCapacity(line);
        return (
          <tbody
            key={line.uniqueId}
            data-testid="bill-line"
            aria-current={selected || undefined}
            onClick={() => onSelect(line.uniqueId!)}
            className={cn('border-b border-border', selected && 'bg-primary-50')}
          >
            <tr>
              <td className="px-2 py-1 align-middle">
                <span className="font-medium text-gray-900">{line.name}</span>
                <span className="ms-2">
                  {line.fireLater
                    ? <span className="rounded bg-amber-100 px-1.5 text-xs font-medium text-amber-800">{t('register_extras.later')}</span>
                    : <KotBadge state={kot[line.item]} />}
                </span>
                {line.selectedVariant && <p className="text-gray-600">{line.selectedVariant.name}</p>}
                {line.selectedAddons && line.selectedAddons.length > 0 && (
                  <p className="text-gray-500">{line.selectedAddons.map(addon => addon.name).join(', ')}</p>
                )}
                {line.comment && <p className="italic text-gray-500">{line.comment}</p>}
              </td>
              <td className="w-px whitespace-nowrap px-1 py-1">
                <div className="flex items-center justify-center gap-1">
                  <Button
                    variant="outline"
                    size="icon"
                    aria-label={t('bill_lines.decrease', { item: line.name })}
                    disabled={disabled || actions.isReducing(line)}
                    onClick={() => actions.dec(line)}
                  >
                    <Minus className="h-4 w-4" />
                  </Button>
                  <QtyInput line={line} disabled={disabled} onCommit={qty => actions.setQty(line, qty)} />
                  <Button
                    variant="outline"
                    size="icon"
                    aria-label={t('bill_lines.increase', { item: line.name })}
                    title={atCapacity ? t('cart.insufficient_capacity') : undefined}
                    disabled={disabled || atCapacity}
                    onClick={() => actions.inc(line)}
                  >
                    <Plus className="h-4 w-4" />
                  </Button>
                </div>
              </td>
              <td className="w-px whitespace-nowrap px-2 py-1 text-end font-semibold tabular-nums">
                {formatCurrency(lineTotal(line))}
              </td>
            </tr>
            {(selected || line.fireLater) && (
              <tr>
                <td colSpan={3} className="px-2 pb-1">
                  <div className="flex items-center justify-end gap-1">
                    {line.fireLater && (
                      <Button variant="outline" className="me-auto h-11" disabled={disabled} onClick={() => actions.toggleLater(line)}>
                        {t('register_extras.fire_now')}
                      </Button>
                    )}
                    {!line.invoiceItemName && !line.fireLater && (
                      <Button
                        variant="ghost"
                        size="icon"
                        aria-label={t('register_extras.fire_later', { item: line.name })}
                        title={t('register_extras.fire_later', { item: line.name })}
                        disabled={disabled}
                        onClick={() => actions.toggleLater(line)}
                      >
                        <Clock className="h-4 w-4" />
                      </Button>
                    )}
                    <Button
                      variant="ghost"
                      size="icon"
                      aria-label={t('bill_lines.note', { item: line.name })}
                      disabled={disabled}
                      onClick={() => onNote(line)}
                    >
                      <MessageSquare className={cn('h-4 w-4', line.comment && 'text-blue-600')} />
                    </Button>
                    <Button
                      variant="ghost"
                      size="icon"
                      aria-label={t('bill_lines.edit', { item: line.name })}
                      disabled={disabled}
                      onClick={() => onEdit(line)}
                    >
                      <Edit className="h-4 w-4" />
                    </Button>
                    <Button
                      variant="ghost"
                      size="icon"
                      className="text-red-500 hover:text-red-600"
                      aria-label={t('bill_lines.remove', { item: line.name })}
                      // A held-back line was never sent, so a locked bill can still drop it.
                      disabled={disabled && !(locked && line.fireLater && !usePOSStore.getState().isPaying)}
                      onClick={() => actions.remove(line)}
                    >
                      <Trash2 className="h-4 w-4" />
                    </Button>
                  </div>
                </td>
              </tr>
            )}
          </tbody>
        );
      })}
    </table>
  );
}
