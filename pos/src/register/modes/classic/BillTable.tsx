import { useEffect, useRef, useState } from 'react';
import { formatCurrency } from '@ury/core';
import { Button, Input, cn, showToast } from '@ury/ui';
import ProductDialog from '../../../components/ProductDialog';
import { t } from '../../../i18n';
import { isCartLocked, setFireLater, usePOSStore, type OrderItem } from '../../../store/pos-store';
import { KotBadge, useKotStatus } from '../../engine/components/KotBadge';
import { LineNoteDialog } from '../../engine/gaps/LineNoteDialog';
import type { BillActions } from '../../engine/useBillActions';
import type { UseMenu } from '../../engine/useMenu';
import { useSendOrder } from '../../engine/useSendOrder';

const round3 = (value: number) => Math.round(value * 1000) / 1000;

/** The line that was just added or raised, else the current selection, else the last line. */
function useSelectedLine(lines: OrderItem[]) {
  const [key, setKey] = useState<string | null>(null);
  const seen = useRef(new Map<string, number>());
  useEffect(() => {
    const changed = lines.find(line => line.quantity > (seen.current.get(line.uniqueId!) ?? 0));
    seen.current = new Map(lines.map(line => [line.uniqueId!, line.quantity]));
    if (changed) setKey(changed.uniqueId!);
  }, [lines]);
  return [lines.find(line => line.uniqueId === key) ?? lines[lines.length - 1], setKey] as const;
}

/** Numbered bill lines, with one row of keys for the selected line. */
export function BillTable({ menu, reduce }: { menu: UseMenu; reduce: BillActions }) {
  const activeOrders = usePOSStore(s => s.activeOrders);
  const getItemPrice = usePOSStore(s => s.getItemPrice);
  const locked = usePOSStore(isCartLocked);
  const loading = usePOSStore(s => s.orderLoading);
  const { send, isSending } = useSendOrder();
  const kot = useKotStatus();
  // qty 0 rows are fully reduced lines the server keeps.
  const lines = activeOrders.filter(line => line.quantity > 0);
  const [selected, select] = useSelectedLine(lines);
  const [qty, setQty] = useState<string | null>(null);
  const [noting, setNoting] = useState<OrderItem | null>(null);
  const [editing, setEditing] = useState<OrderItem | null>(null);

  const disabled = locked || loading || isSending;
  const off = disabled || !selected;
  const left = selected ? menu.headroom(selected) : undefined;
  const atCapacity = left !== undefined && left <= 0;

  const setQuantity = (line: OrderItem, quantity: number) => {
    const state = usePOSStore.getState();
    if (quantity <= 0) {
      void state.removeFromOrder(line.uniqueId!);
      return;
    }
    if (!state.validateQuantity(quantity)) {
      showToast.error(t('errors.max_quantity_reached'));
      return;
    }
    if (left !== undefined && quantity - line.quantity > left) {
      showToast.error(t('cart.insufficient_capacity'));
      return;
    }
    void state.updateQuantity(line.uniqueId!, quantity);
  };

  const decrease = () => {
    if (!selected) return;
    // A saved printed row is reduced on the server, which raises the cancel-KOT.
    if (reduce.reduceQty.allowed && selected.invoiceItemName) {
      void reduce.reduceQty.run({ name: selected.invoiceItemName, item_name: selected.name, qty: selected.quantity });
      return;
    }
    setQuantity(selected, Math.max(0, round3(selected.quantity - 1)));
  };

  const commitQty = () => {
    const value = Number(qty);
    if (selected && qty?.trim() && Number.isFinite(value) && value >= 0) setQuantity(selected, round3(value));
    setQty(null);
  };

  const toggleLater = () => {
    if (!selected) return;
    setFireLater(selected.uniqueId!, !selected.fireLater);
    // A sent order goes to the kitchen at once; a new one includes the line when it is sent.
    if (selected.fireLater && usePOSStore.getState().isUpdatingOrder) void send({ keepOpen: true });
  };

  const keys = 'h-11 min-w-0 px-0.5 text-xs font-semibold xl:text-sm';

  return (
    <>
      <div className="min-h-24 flex-1 overflow-y-auto border-y border-border bg-white">
        {loading ? (
          <p role="status" className="p-4 text-center text-sm text-gray-500">{t('cart.loading_order')}</p>
        ) : lines.length === 0 ? (
          <p className="p-4 text-center text-sm text-gray-500">{t('cart.empty_title')}</p>
        ) : (
          <table className="w-full border-collapse text-sm">
            <thead className="sticky top-0 bg-gray-900 text-white">
              <tr>
                <th scope="col" className="w-8 px-1 py-1 text-start">{t('pos_mode.classic.number')}</th>
                <th scope="col" className="px-1 py-1 text-start">{t('pos_mode.classic.item')}</th>
                <th scope="col" className="px-1 py-1 text-end">{t('pos_mode.classic.qty')}</th>
                <th scope="col" className="px-1 py-1 text-end">{t('pos_mode.classic.price')}</th>
                <th scope="col" className="px-2 py-1 text-end">{t('pos_mode.classic.amount')}</th>
              </tr>
            </thead>
            <tbody>
              {lines.map((line, index) => {
                const current = selected?.uniqueId === line.uniqueId;
                const price = getItemPrice(line);
                return (
                  <tr
                    key={line.uniqueId}
                    data-testid="classic-line"
                    aria-selected={current}
                    className={cn('cursor-pointer border-b border-border', current && 'bg-amber-100')}
                    onClick={() => {
                      select(line.uniqueId!);
                      setQty(null);
                    }}
                  >
                    <td className="px-1 tabular-nums">{index + 1}</td>
                    <td className="px-1">
                      <button type="button" className="flex min-h-11 w-full flex-col justify-center text-start focus-visible:ring-2 focus-visible:ring-gray-900">
                        <span className="font-semibold">{line.name}</span>
                        {line.selectedVariant && <span className="text-xs text-gray-600">{line.selectedVariant.name}</span>}
                        {line.selectedAddons && line.selectedAddons.length > 0 && (
                          <span className="text-xs text-gray-600">{line.selectedAddons.map(a => a.name).join(', ')}</span>
                        )}
                        {line.comment && <span className="text-xs italic text-gray-600">{line.comment}</span>}
                        {line.fireLater
                          ? <span className="text-xs font-semibold text-amber-800">{t('register_extras.later')}</span>
                          : <KotBadge state={kot[line.item]} />}
                      </button>
                    </td>
                    <td className="px-1 text-end tabular-nums">{line.quantity}</td>
                    <td className="px-1 text-end tabular-nums">{formatCurrency(price)}</td>
                    <td className="px-2 text-end font-semibold tabular-nums">{formatCurrency(price * line.quantity)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </div>

      {locked && <p role="status" className="px-2 text-sm text-amber-800">{t('errors.merged_bill_locked')}</p>}
      {!locked && atCapacity && (
        <p role="status" className="px-2 text-sm text-amber-800">{t('cart.insufficient_capacity')}</p>
      )}

      {qty !== null && selected ? (
        <form
          className="flex gap-1 px-1"
          onSubmit={event => {
            event.preventDefault();
            commitQty();
          }}
        >
          <Input
            type="number"
            inputMode="decimal"
            min={0}
            step="any"
            autoFocus
            className="h-11 flex-1"
            aria-label={t('bill_lines.quantity', { item: selected.name })}
            value={qty}
            onChange={event => setQty(event.target.value)}
            onKeyDown={event => {
              if (event.key === 'Escape') setQty(null);
            }}
          />
          <Button type="submit" className="h-11" disabled={off}>{t('common.apply')}</Button>
          <Button type="button" variant="outline" className="h-11" onClick={() => setQty(null)}>{t('common.cancel')}</Button>
        </form>
      ) : (
        <div role="group" aria-label={t('pos_mode.classic.line_keys')} className="grid grid-cols-7 gap-1 px-1">
          <Button
            variant="outline"
            className={cn(keys, 'text-xl')}
            aria-label={t('bill_lines.increase', { item: selected?.name ?? '' })}
            disabled={off || atCapacity}
            onClick={() => selected && setQuantity(selected, round3(selected.quantity + 1))}
          >
            +
          </Button>
          <Button
            variant="outline"
            className={cn(keys, 'text-xl')}
            aria-label={t('bill_lines.decrease', { item: selected?.name ?? '' })}
            disabled={off || (Boolean(selected?.invoiceItemName) && reduce.reducingItemKey === selected?.invoiceItemName)}
            onClick={decrease}
          >
            −
          </Button>
          <Button variant="outline" className={keys} disabled={off} onClick={() => setQty(String(selected!.quantity))}>
            {t('pos_mode.classic.qty')}
          </Button>
          <Button variant="outline" className={keys} disabled={off} onClick={() => setNoting(selected!)}>
            {t('pos_mode.classic.note')}
          </Button>
          <Button
            variant="outline"
            className={keys}
            disabled={off}
            onClick={() => {
              usePOSStore.getState().setSelectedItem({ ...selected! });
              setEditing(selected!);
            }}
          >
            {t('pos_mode.classic.options')}
          </Button>
          <Button
            variant="outline"
            className={keys}
            // A line already on the order cannot be held back.
            disabled={off || Boolean(selected?.invoiceItemName && !selected.fireLater)}
            title={selected?.invoiceItemName && !selected.fireLater ? t('pos_mode.classic.already_sent') : undefined}
            onClick={toggleLater}
          >
            {selected?.fireLater ? t('register_extras.fire_now') : t('register_extras.later')}
          </Button>
          <Button
            className={cn(keys, 'bg-red-700 text-white hover:bg-red-800')}
            // A held-back line is not on the bill, so even a merged bill can drop it.
            disabled={!selected || (disabled && !(locked && selected.fireLater))}
            onClick={() => selected && void usePOSStore.getState().removeFromOrder(selected.uniqueId!)}
          >
            {t('pos_mode.classic.void')}
          </Button>
        </div>
      )}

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
          onSave={note => void usePOSStore.getState().updateItemComment(noting.uniqueId!, note)}
          onClose={() => setNoting(null)}
        />
      )}
    </>
  );
}
