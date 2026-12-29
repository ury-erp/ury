import {
  useEffect, useRef, useState,
  type KeyboardEvent as ReactKeyboardEvent, type MouseEvent as ReactMouseEvent,
} from 'react';
import { X } from 'lucide-react';
import { formatCurrency } from '@ury/core';
import { Button, Input, Spinner, cn, showToast } from '@ury/ui';
import ProductDialog from '../../../components/ProductDialog';
import { DEFAULT_PAYMENT_MODE, DINE_IN } from '../../../data/order-types';
import { t } from '../../../i18n';
import { formatMergedTableLabel } from '../../../lib/table-utils';
import { isCartLocked, usePOSStore, type MenuItem, type OrderItem } from '../../../store/pos-store';
import { BillActionDialogs } from '../../engine/components/BillActionDialogs';
import { BillHeader } from '../../engine/components/BillHeader';
import { BillLines } from '../../engine/components/BillLines';
import { MoreActions } from '../../engine/components/MoreActions';
import { PayPanel } from '../../engine/components/PayPanel';
import { RegisterActions, useRegisterActions } from '../../engine/components/RegisterActions';
import { useHeldOrders, MAX_HELD } from '../../engine/gaps/held-orders';
import { LineNoteDialog } from '../../engine/gaps/LineNoteDialog';
import { newBill, useBill } from '../../engine/useBill';
import { useBillActions, useCartBill } from '../../engine/useBillActions';
import { useItemTap } from '../../engine/useItemTap';
import { useMenu } from '../../engine/useMenu';
import { payTargetFromSaved, type PaymentTarget } from '../../engine/usePayment';
import { useTotalsPreview } from '../../engine/useTotalsPreview';
import { parseCommand, pickItem, searchItems } from './command';
import { SHORTCUTS, findShortcut, type KeyAction } from './keys';

// Gaps this short between keys come from a barcode scanner, not from a person.
const SCAN_GAP_MS = 30;

const round3 = (value: number) => Math.round(value * 1000) / 1000;
const dialogOpen = () => document.querySelector('[role="dialog"]') !== null;
const isField = (node: EventTarget | null) =>
  node instanceof HTMLElement && (node.matches('input, textarea, select') || node.isContentEditable);
const plainLine = (item: MenuItem) =>
  usePOSStore.getState().activeOrders.find(line =>
    line.id === item.id && !line.comment && !line.selectedVariant && !line.selectedAddons?.length && !line.fireLater);

export default function KeyboardMode() {
  const menu = useMenu();
  const tap = useItemTap(menu);
  const bill = useBill();
  const cart = useCartBill();
  const actions = useBillActions(cart.bill, cart);
  const preview = useTotalsPreview({ enabled: bill.isEstimate });
  const held = useHeldOrders();
  const activeOrders = usePOSStore(s => s.activeOrders);
  const saved = usePOSStore(s => s.savedInvoice);
  const orderType = usePOSStore(s => s.selectedOrderType);
  const discountOn = usePOSStore(s => s.posProfile?.enable_discount === 1);
  const paymentModes = usePOSStore(s => s.paymentModes);
  const locked = usePOSStore(isCartLocked);

  const [text, setText] = useState('');
  const [highlight, setHighlight] = useState(0);
  const [moved, setMoved] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [payName, setPayName] = useState<string | null>(null);
  const [change, setChange] = useState(0);
  const [noting, setNoting] = useState<OrderItem | null>(null);
  const [editing, setEditing] = useState<OrderItem | null>(null);

  const inputRef = useRef<HTMLInputElement>(null);
  const headerRef = useRef<HTMLDivElement>(null);
  const payRef = useRef<HTMLDivElement>(null);
  const moreRef = useRef<HTMLDivElement>(null);
  const payFocus = useRef<'cash' | 'discount'>('cash');
  const keyTimes = useRef<number[]>([]);

  const actionOptions = {
    keepOpenOnSend: true,
    onPay: (target: PaymentTarget) => {
      setChange(0);
      setPayName(target.invoice);
    },
  };
  const register = useRegisterActions(actionOptions);

  const paying = payName !== null && saved?.name === payName ? saved : null;
  const lines = activeOrders.filter(line => line.quantity > 0);
  const current = lines.find(line => line.uniqueId === selected) ?? lines[lines.length - 1] ?? null;

  const command = parseCommand(text);
  // A typed term searches the whole menu (as a scan must); the course filter is for browsing.
  const results = command.term ? searchItems(menu.allItems, command.term) : menu.items;
  const picked = pickItem(results, command.term, highlight, moved);
  const marked = picked ? results.indexOf(picked) : -1;

  const focusCommand = () => inputRef.current?.focus();

  const focusPay = () => {
    const panel = payRef.current;
    if (!panel) return;
    const cash = paymentModes.includes(DEFAULT_PAYMENT_MODE) ? DEFAULT_PAYMENT_MODE : paymentModes[0];
    const inputs = Array.from(panel.querySelectorAll<HTMLInputElement>('input[type="number"]'));
    // The discount field is the only number field without a payment mode's name.
    const target = payFocus.current === 'discount'
      ? inputs.find(input => !input.getAttribute('aria-label'))
      : inputs.find(input => input.getAttribute('aria-label') === cash);
    target?.focus();
    target?.select();
  };

  const isPaying = Boolean(paying);
  useEffect(() => {
    if (!isPaying) {
      focusCommand();
      return;
    }
    const timer = setTimeout(focusPay, 0);
    return () => clearTimeout(timer);
  }, [isPaying, paymentModes]);

  // Keep the line that was just added or increased selected.
  const previous = useRef(activeOrders);
  useEffect(() => {
    const before = new Map(previous.current.map(line => [line.uniqueId, line.quantity]));
    previous.current = activeOrders;
    const touched = activeOrders.find(line => line.quantity > (before.get(line.uniqueId) ?? 0));
    if (touched?.uniqueId) setSelected(touched.uniqueId);
  }, [activeOrders]);

  const type = (value: string) => {
    setText(value);
    setMoved(false);
    setHighlight(0);
  };

  const addItem = (item: MenuItem, qty: number): boolean => {
    if (qty === 1) return tap.add(item);
    if (!(qty > 0)) return false;
    const before = plainLine(item)?.quantity ?? 0;
    const left = menu.headroom(item);
    if (left !== undefined && qty > left) {
      showToast.error(t('cart.insufficient_capacity'));
      return false;
    }
    if (!usePOSStore.getState().validateQuantity(round3(before + qty))) {
      showToast.error(t('errors.max_quantity_reached'));
      return false;
    }
    if (!tap.add(item)) return false;
    const line = plainLine(item);
    if (line) usePOSStore.getState().updateQuantity(line.uniqueId!, round3(before + qty));
    return true;
  };

  const setQuantity = (line: OrderItem, quantity: number) => {
    const state = usePOSStore.getState();
    const reducible = actions.reduceQty.allowed && line.invoiceItemName;
    if (quantity < line.quantity && reducible) {
      // Sent rows of a printed bill go down one at a time, with a cancel KOT.
      if (quantity === Math.max(0, round3(line.quantity - 1))) {
        actions.reduceQty.run({ name: line.invoiceItemName!, item_name: line.name, qty: line.quantity });
      } else showToast.error(t('register_keys.use_minus'));
      return;
    }
    if (quantity <= 0) {
      state.removeFromOrder(line.uniqueId!);
      return;
    }
    if (!state.validateQuantity(quantity)) {
      showToast.error(t('errors.max_quantity_reached'));
      return;
    }
    const left = menu.headroom(line);
    if (left !== undefined && quantity - line.quantity > left) {
      showToast.error(t('cart.insufficient_capacity'));
      return;
    }
    state.updateQuantity(line.uniqueId!, quantity);
  };

  const submit = (value: string) => {
    const parsed = parseCommand(value);
    if (parsed.kind === 'set') {
      if (current) setQuantity(current, parsed.qty);
      else showToast.error(t('register_keys.no_line'));
      type('');
      return;
    }
    if (!parsed.term && !moved) return;
    // Built from the field's own value: a scanner's Enter can arrive before a re-render.
    const item = moved ? results[highlight] : pickItem(searchItems(menu.allItems, parsed.term), parsed.term, 0, false);
    if (!item) {
      showToast.error(t('register_keys.no_match', { term: parsed.term }));
      inputRef.current?.select();
      return;
    }
    setChange(0);
    if (addItem(item, parsed.qty)) type('');
    else inputRef.current?.select();
  };

  const openOptions = () => {
    const item = text.trim() ? results[Math.max(0, marked)] : null;
    if (item) {
      tap.openOptions(item);
      return;
    }
    if (!current) {
      showToast.error(t('register_keys.no_line'));
      return;
    }
    if (locked) {
      showToast.error(t('errors.merged_bill_locked'));
      return;
    }
    usePOSStore.getState().setSelectedItem({ ...current });
    setEditing(current);
  };

  const step = (delta: number) => {
    const size = text.trim() ? results.length : lines.length;
    if (!size) return;
    if (text.trim()) {
      setHighlight(Math.min(size - 1, Math.max(0, Math.max(0, marked) + delta)));
      setMoved(true);
    } else {
      const index = lines.findIndex(line => line.uniqueId === current?.uniqueId);
      setSelected(lines[Math.min(size - 1, Math.max(0, index + delta))].uniqueId!);
    }
  };

  const onCommandKey = (event: ReactKeyboardEvent<HTMLInputElement>) => {
    if (event.altKey || event.ctrlKey || event.metaKey || event.nativeEvent.isComposing || dialogOpen()) return;
    const { key } = event;
    const empty = !event.currentTarget.value;
    if (key === 'Enter') {
      event.preventDefault();
      if (event.repeat) return;
      if (event.shiftKey) openOptions();
      else submit(event.currentTarget.value);
    } else if (key === 'ArrowDown' || key === 'ArrowUp') {
      event.preventDefault();
      step(key === 'ArrowDown' ? 1 : -1);
    } else if (key === 'Escape') {
      if (!empty) type('');
      else setPayName(null);
    } else if (empty && current && (key === '+' || key === '-' || key === 'Delete')) {
      event.preventDefault();
      if (key === 'Delete') usePOSStore.getState().removeFromOrder(current.uniqueId!);
      else setQuantity(current, Math.max(0, round3(current.quantity + (key === '+' ? 1 : -1))));
    }
  };

  const sendReason = register.canSend || register.isSending
    ? null
    : !lines.length
      ? t('errors.empty_order')
      : locked
        ? t('errors.merged_bill_locked')
        : bill.isSaved && !bill.isDirty
          ? t('register_keys.nothing_to_send')
          : t('common.loading');

  const reasons: Partial<Record<KeyAction, string | null | undefined>> = {
    hold: held.canHold || held.orders.length ? null : t('register_keys.nothing_to_hold'),
    send: sendReason,
    print: actions.print.allowed ? null : actions.print.reason,
    pay: !lines.length ? t('errors.empty_order') : register.payBlockedReason,
    discount: !discountOn
      ? t('register_keys.discount_off')
      : saved?.mergedInvoice
        ? t('payment.merged_no_discount')
        : !lines.length ? t('errors.empty_order') : register.payBlockedReason,
    note: !current ? t('register_keys.no_line') : locked ? t('errors.merged_bill_locked') : null,
  };

  const hold = () => {
    if (!held.canHold) {
      const label = t('register_extras.held_count', { count: held.orders.length });
      Array.from(headerRef.current?.querySelectorAll('button') ?? [])
        .find(button => button.textContent === label)?.click();
      return;
    }
    const outcome = held.hold();
    if (outcome === 'held') showToast.success(t('register_extras.held_saved'));
    if (outcome === 'full') showToast.error(t('register_extras.held_full', { max: MAX_HELD }));
    if (outcome === 'failed') showToast.error(t('register_extras.held_failed'));
  };

  const pay = (focus: 'cash' | 'discount') => {
    payFocus.current = focus;
    if (paying) focusPay();
    else void register.pay();
  };

  const run = (action: KeyAction) => {
    const reason = reasons[action];
    if (reason) {
      showToast.error(reason);
      return;
    }
    const header = headerRef.current;
    const types = header?.querySelector<HTMLElement>('[role="group"]');
    switch (action) {
      case 'hold': return hold();
      case 'new': return register.newOrder();
      case 'type': return types?.querySelector<HTMLElement>('[aria-pressed="true"]')?.focus();
      case 'table': {
        // The header's table button follows the order types; Dine In is the first type.
        const button = (orderType === DINE_IN ? types?.nextElementSibling : types?.firstElementChild) as
          HTMLButtonElement | null | undefined;
        if (button?.disabled) showToast.error(button.title || t('register_keys.table_unavailable'));
        return button?.click();
      }
      case 'customer': {
        // The picker is a search field, or a "change" button once a customer is chosen.
        const block = types?.parentElement;
        const field = block?.querySelector<HTMLElement>('input, select')
          ?? Array.from(block?.querySelectorAll('button') ?? [])
            .find(button => button.textContent === t('common.change'));
        return field?.focus();
      }
      case 'note': return setNoting(current);
      case 'options': return openOptions();
      case 'send': void register.send(); return;
      // Runs inside the key press, so the print window is not blocked.
      case 'print': void actions.print.run(); return;
      case 'pay': return pay('cash');
      case 'discount': return pay('discount');
      case 'more': return moreRef.current?.querySelector('button')?.click();
    }
  };

  const onWindowKey = useRef<(event: KeyboardEvent) => void>(() => {});
  onWindowKey.current = (event) => {
    const shortcut = findShortcut(event);
    // Claimed even when ignored, so F3, F7 and F10 never fall through to the browser.
    if (shortcut) event.preventDefault();
    if (dialogOpen()) return;
    const fromCommand = event.target === inputRef.current;
    if (!fromCommand && isField(event.target)) return;
    if (shortcut) {
      if (!event.repeat) run(shortcut.action);
      return;
    }
    // Typing or scanning with a button focused goes to the command box, or the amount while paying.
    if (!fromCommand && !event.ctrlKey && !event.metaKey && !event.altKey && event.key.length === 1 && event.key !== ' ') {
      if (paying) {
        payFocus.current = 'cash';
        focusPay();
      } else focusCommand();
    }
  };

  useEffect(() => {
    const listener = (event: KeyboardEvent) => onWindowKey.current(event);
    // Capture phase: an open dialog is still in the page when its Escape arrives.
    window.addEventListener('keydown', listener, true);
    return () => window.removeEventListener('keydown', listener, true);
  }, []);

  const onPayKey = (event: ReactKeyboardEvent<HTMLDivElement>) => {
    if (dialogOpen()) return;
    const target = event.target as HTMLElement;
    if (event.key === 'Escape') {
      event.preventDefault();
      setPayName(null);
      return;
    }
    if (target.tagName !== 'INPUT') return;
    if (event.key !== 'Enter') {
      if (event.key.length === 1) keyTimes.current = [...keyTimes.current.slice(-2), event.timeStamp];
      return;
    }
    event.preventDefault();
    const times = keyTimes.current;
    keyTimes.current = [];
    if (event.repeat) return;
    if (times.length === 3 && times[1] - times[0] < SCAN_GAP_MS && times[2] - times[1] < SCAN_GAP_MS) {
      showToast.error(t('register_keys.scan_while_paying'));
      (target as HTMLInputElement).select();
      return;
    }
    if (!target.getAttribute('aria-label')) {
      (target.nextElementSibling as HTMLElement | null)?.click();
      return;
    }
    payRef.current?.querySelector<HTMLButtonElement>('[data-testid="pay-button"]')?.click();
  };

  // A click on a button or a row hands the keyboard back to the command box.
  const onClick = (event: ReactMouseEvent) => {
    const target = event.target as HTMLElement;
    if (dialogOpen() || isField(target) || target.closest('label') || payRef.current?.contains(target)) return;
    if (document.activeElement && isField(document.activeElement) && document.activeElement !== inputRef.current) return;
    focusCommand();
  };

  // Focus that falls to the page (a dialog closed, a button went away) returns to the box.
  const onBlur = () => {
    setTimeout(() => {
      if (document.activeElement === document.body && !dialogOpen()) focusCommand();
    }, 0);
  };

  const estimate = bill.isEstimate && preview.isEstimate;
  const taxes = bill.isEstimate ? preview.totalTaxes : bill.taxes;
  const total = bill.isEstimate ? preview.total : bill.total;

  return (
    <div
      data-testid="mode-keyboard"
      className="flex h-full w-full min-h-0 flex-col bg-gray-50"
      onClick={onClick}
      onBlur={onBlur}
    >
      <div className="flex items-center gap-2 border-b border-border bg-white p-2">
        <Input
          ref={inputRef}
          autoFocus
          autoComplete="off"
          spellCheck={false}
          role="combobox"
          aria-expanded="true"
          aria-controls="keyboard-results"
          aria-activedescendant={marked >= 0 && results[marked] ? `keyboard-item-${results[marked].id}` : undefined}
          aria-label={t('register_keys.command_label')}
          placeholder={t('register_keys.placeholder')}
          className="h-12 flex-1 text-lg"
          value={text}
          onChange={event => {
            type(event.target.value);
            setPayName(null);
          }}
          onKeyDown={onCommandKey}
        />
        {change > 0 && (
          <p role="status" className="text-lg font-semibold text-yellow-700">
            {t('payment.change_due', { amount: formatCurrency(change) })}
          </p>
        )}
      </div>

      <div className="grid min-h-0 flex-1 grid-cols-[minmax(0,1fr)_minmax(0,1fr)_18rem] xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_22rem]">
        {paying ? (
          <section aria-label={t('payment.title')} className="min-h-0 overflow-y-auto border-e border-border bg-white p-3">
            <div className="mb-2 flex items-center justify-between gap-2">
              <h2 className="text-base font-semibold">{t('payment.title')}</h2>
              <Button variant="ghost" className="h-11 gap-1" onClick={() => setPayName(null)}>
                <X className="h-4 w-4" />
                {t('common.cancel')} (Esc)
              </Button>
            </div>
            <div ref={payRef} onKeyDown={onPayKey} className="[&_button]:min-h-11 [&_input]:min-h-11">
              <PayPanel
                target={payTargetFromSaved(
                  paying,
                  paying.table ? formatMergedTableLabel(paying.table, paying.mergedTables) : null,
                )}
                onPaid={({ change: due }) => {
                  setPayName(null);
                  newBill({ discard: true });
                  setChange(due);
                }}
              />
            </div>
          </section>
        ) : (
          <section aria-label={t('register_keys.results')} className="flex min-h-0 flex-col border-e border-border">
            <div className="flex gap-1 overflow-x-auto p-2">
              <Button
                variant={menu.filter === 'special' ? 'default' : 'outline'}
                className="h-11 shrink-0"
                aria-pressed={menu.filter === 'special'}
                onClick={() => menu.setFilter(menu.filter === 'special' ? 'all' : 'special')}
              >
                {t('register_keys.special')}
              </Button>
              {menu.courses.map(course => (
                <Button
                  key={course.name}
                  variant={menu.course === course.name ? 'default' : 'outline'}
                  className="h-11 shrink-0"
                  aria-pressed={menu.course === course.name}
                  onClick={() => menu.setCourse(menu.course === course.name ? '' : course.name)}
                >
                  {course.label}
                </Button>
              ))}
            </div>
            {menu.loading ? (
              <div className="flex flex-1 items-center justify-center">
                <Spinner message={t('common.loading')} />
              </div>
            ) : menu.error && !menu.allItems.length ? (
              <div role="alert" className="flex flex-1 flex-col items-center justify-center gap-2 p-4 text-center">
                <p className="text-sm text-red-700">{menu.error}</p>
                <Button className="h-11" onClick={() => void usePOSStore.getState().fetchMenuItems()}>
                  {t('register_keys.retry')}
                </Button>
              </div>
            ) : results.length === 0 ? (
              <p className="p-4 text-center text-sm text-gray-500">{t('register_keys.no_items')}</p>
            ) : (
              <ul id="keyboard-results" role="listbox" className="min-h-0 flex-1 overflow-y-auto">
                {results.map((item, index) => {
                  const unavailable = menu.isUnavailable(item);
                  return (
                    <li key={item.id} role="presentation">
                      <button
                        type="button"
                        role="option"
                        id={`keyboard-item-${item.id}`}
                        aria-selected={index === marked}
                        aria-disabled={unavailable || undefined}
                        ref={node => {
                          if (index === marked) node?.scrollIntoView?.({ block: 'nearest' });
                        }}
                        className={cn(
                          'flex min-h-11 w-full items-center gap-3 border-b border-border bg-white px-3 py-1 text-start',
                          'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring',
                          index === marked && 'bg-primary-50 ring-2 ring-inset ring-primary-600',
                          unavailable && 'opacity-50',
                        )}
                        {...tap.bind(item)}
                      >
                        <span className="w-16 shrink-0 truncate font-mono text-sm text-gray-500">{item.item}</span>
                        <span className="min-w-0 flex-1 text-sm font-medium text-gray-900">
                          {item.name}
                          {unavailable && <span className="block text-xs text-red-700">{menu.unavailableReason(item)}</span>}
                        </span>
                        <span className="text-sm tabular-nums">{formatCurrency(Number(item.price))}</span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
          </section>
        )}

        <section aria-label={t('register_keys.bill')} className="flex min-h-0 flex-col border-e border-border bg-white">
          {locked && <p role="status" className="bg-amber-50 p-2 text-sm text-amber-800">{t('errors.merged_bill_locked')}</p>}
          <div className="min-h-0 flex-1 overflow-y-auto">
            <BillLines
              selectedKey={current?.uniqueId}
              onSelect={setSelected}
              headroom={menu.headroom}
              reduce={actions}
              empty={<p className="p-4 text-center text-sm text-gray-500">{t('register_keys.empty_bill')}</p>}
            />
          </div>
        </section>

        <aside className="flex min-h-0 flex-col bg-white">
          <div ref={headerRef} className="min-h-0 flex-1 overflow-y-auto p-2">
            <BillHeader />
          </div>
          <div className="space-y-2 border-t border-border p-2">
            {!estimate && taxes > 0 && (
              <div className="flex justify-between text-sm text-gray-600">
                <span>{t('register_keys.tax')}</span>
                <span className="tabular-nums">{formatCurrency(taxes)}</span>
              </div>
            )}
            <div className="flex items-baseline justify-between gap-2">
              <span className="text-sm font-medium">
                {t('register_keys.total')}
                {estimate && lines.length > 0 && <span className="ms-1 text-xs text-gray-500">({t('register.before_tax')})</span>}
              </span>
              <span className="text-2xl font-bold tabular-nums" data-testid="keyboard-total">{formatCurrency(total)}</span>
            </div>
            <div ref={moreRef}>
              <MoreActions actions={actions} className="w-full" />
            </div>
            <RegisterActions {...actionOptions} className="[&>div]:flex-wrap" />
          </div>
        </aside>
      </div>

      <nav aria-label={t('register_keys.legend')} className="grid grid-cols-6 gap-1 border-t border-border bg-white p-1 xl:grid-cols-12">
        {SHORTCUTS.map(shortcut => {
          const reason = reasons[shortcut.action];
          return (
            <button
              key={shortcut.action}
              type="button"
              aria-disabled={Boolean(reason) || undefined}
              aria-keyshortcuts={[shortcut.fkey, `Alt+${shortcut.alt.slice(3)}`].filter(Boolean).join(' ')}
              title={reason ?? undefined}
              className={cn(
                'flex min-h-11 flex-col items-center justify-center rounded-md border border-border px-1 text-xs leading-tight',
                'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                reason && 'opacity-50',
              )}
              onClick={() => run(shortcut.action)}
            >
              <kbd className="font-sans font-semibold text-primary-700" dir="ltr">
                {shortcut.fkey ? `${shortcut.fkey} · ` : ''}Alt+{shortcut.alt.slice(3)}
              </kbd>
              <span>{t(shortcut.labelKey)}</span>
            </button>
          );
        })}
      </nav>

      <BillActionDialogs actions={actions} />
      {tap.isDialogOpen && <ProductDialog onClose={tap.closeDialog} />}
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
