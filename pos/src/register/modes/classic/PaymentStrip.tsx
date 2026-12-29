import { useEffect, useRef, useState } from 'react';
import { formatCurrency } from '@ury/core';
import { Button, Input } from '@ury/ui';
import { DEFAULT_PAYMENT_MODE } from '../../../data/order-types';
import { t } from '../../../i18n';
import { isCartDirty, usePOSStore } from '../../../store/pos-store';
import { newBill } from '../../engine/useBill';
import { LoyaltyRedeem } from '../../engine/gaps/LoyaltyRedeem';
import { payTargetFromSaved, quickCashAmounts, usePayment, type PaymentTarget } from '../../engine/usePayment';
import { useRegisterActions } from '../../engine/components/RegisterActions';

/** A key tapped before the order was sent; applied once the saved bill is on screen. */
interface Intent {
  /** Omitted for the Discount key. */
  mode?: string;
  /** Omitted: the whole amount due. */
  amount?: number;
  discount?: boolean;
}

export interface PaymentStripProps {
  /** Shown before the order is saved; the saved bill's own total is used after. */
  amount: number;
  beforeTax: boolean;
  /** Change from the last payment, shown until the next bill starts. */
  change: number;
  onStart: () => void;
  onPaid: (change: number) => void;
}

// One fixed height before, during and after payment, so the keys above it never move.
const STRIP = 'flex min-h-[6.5rem] shrink-0 items-center gap-2 xl:gap-3 border-t-2 border-gray-900 bg-white px-2 py-1';

// A row that does not fit scrolls sideways instead of wrapping.
const ROW = 'flex items-center gap-2 overflow-x-auto [&>*]:shrink-0';

const cashModeOf = (modes: string[]) => (modes.includes(DEFAULT_PAYMENT_MODE) ? DEFAULT_PAYMENT_MODE : modes[0]);

function Due({ amount, note, discount = 0 }: { amount: number; note?: string; discount?: number }) {
  return (
    <div className="min-w-24 shrink-0 xl:min-w-32">
      <p className="text-xs font-medium text-gray-600">{note ?? t('payment.amount_due')}</p>
      <p className="text-2xl font-bold tabular-nums" data-testid="classic-due">{formatCurrency(amount)}</p>
      {discount > 0 && <p className="text-xs text-green-700">{t('payment.discount')} -{formatCurrency(discount)}</p>}
    </div>
  );
}

function LivePayment({ target, intent, onStart, onPaid }: Pick<PaymentStripProps, 'onStart' | 'onPaid'> & {
  target: PaymentTarget;
  intent: { current: Intent | null };
}) {
  const [loyalty, setLoyalty] = useState({ points: 0, amount: 0 });
  const payment = usePayment(target, {
    ...(loyalty.points ? { loyaltyPoints: loyalty.points, loyaltyAmount: loyalty.amount } : {}),
    onPaid: ({ invoice, change }) => {
      // The paid bill leaves the till; a bill opened while it was paid stays.
      if (usePOSStore.getState().savedInvoice?.name === invoice) newBill({ discard: true });
      onPaid(change);
    },
  });
  const payKey = useRef<HTMLButtonElement>(null);
  const discountInput = useRef<HTMLInputElement>(null);
  const modes: string[] = payment.paymentModes;
  const cash = cashModeOf(modes);
  const otherTotal = payment.payments
    .filter(entry => entry.mode_of_payment !== cash)
    .reduce((sum, entry) => sum + entry.amount, 0);
  const cashKeys = quickCashAmounts(Math.max(0, Math.round((payment.amountDue - otherTotal) * 100) / 100));

  useEffect(() => {
    onStart();
    const wanted = intent.current;
    intent.current = null;
    if (!wanted) return;
    if (wanted.discount) {
      discountInput.current?.focus();
      return;
    }
    if (!wanted.mode) return;
    if (wanted.amount === undefined) payment.payWith(wanted.mode);
    else payment.setPaymentInput(wanted.mode, String(wanted.amount));
    payKey.current?.focus();
    // Once, for the bill this strip was opened for.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <section aria-label={t('pos_mode.classic.payment')} className={STRIP}>
      <Due amount={payment.amountDue} discount={payment.appliedDiscount} />

      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <div className={ROW}>
          {modes.map(mode => (
            <div key={mode} className="flex items-center gap-1">
              <Button variant="outline" className="h-11" disabled={payment.isProcessing} onClick={() => payment.payWith(mode)}>
                {mode}
              </Button>
              <Input
                type="number"
                min="0"
                step="0.01"
                className="h-11 w-20 px-2 xl:w-24 xl:px-3"
                aria-label={mode}
                placeholder={t('payment.amount_placeholder')}
                value={payment.paymentInputs[mode] || ''}
                disabled={payment.isProcessing}
                onChange={event => payment.setPaymentInput(mode, event.target.value)}
                onFocus={event => {
                  const input = event.currentTarget;
                  payment.focusPaymentInput(mode);
                  // Selected, so typing replaces the filled amount instead of adding to it.
                  requestAnimationFrame(() => input.select());
                }}
                // A click would otherwise drop the selection.
                onMouseUp={event => event.preventDefault()}
              />
            </div>
          ))}
          {payment.discountEnabled && (
            <div className="flex items-center gap-1">
              {(['percentage', 'amount'] as const).map(type => (
                <Button
                  key={type}
                  variant={payment.discountType === type ? 'default' : 'outline'}
                  className="h-11 min-w-11"
                  aria-pressed={payment.discountType === type}
                  aria-label={t(`payment.discount_type_${type}`)}
                  disabled={payment.discountLocked || payment.isProcessing}
                  onClick={() => payment.setDiscountType(type)}
                >
                  {type === 'percentage'
                    ? t('payment.discount_type_percentage')
                    : payment.currencySymbol || t('payment.discount_type_amount')}
                </Button>
              ))}
              <Input
                ref={discountInput}
                type="number"
                className="h-11 w-24 px-2 xl:w-28 xl:px-3"
                aria-label={t('payment.discount')}
                placeholder={t('payment.discount')}
                value={payment.discountValue}
                disabled={payment.discountLocked || payment.isProcessing}
                onChange={event => payment.setDiscountValue(event.target.value)}
              />
              <Button
                variant="outline"
                className="h-11"
                disabled={payment.discountLocked || payment.isProcessing || payment.isPreviewing}
                onClick={payment.applyDiscount}
              >
                {t('common.apply')}
              </Button>
              {payment.discountLocked && <p className="max-w-32 text-xs text-gray-600">{t('payment.merged_no_discount')}</p>}
            </div>
          )}
        </div>
        <div className={ROW}>
          {cash && cashKeys.length > 0 && (
            <div className="flex gap-2" role="group" aria-label={t('payment.quick_cash')}>
              {cashKeys.map((amount, index) => (
                <Button
                  key={amount}
                  variant="secondary"
                  className="h-11 min-w-16 px-2 font-bold xl:min-w-20 xl:px-4 tabular-nums"
                  disabled={payment.isProcessing}
                  onClick={() => payment.setPaymentInput(cash, String(amount))}
                >
                  {index === 0 ? t('payment.exact') : formatCurrency(amount)}
                </Button>
              ))}
            </div>
          )}
          <LoyaltyRedeem
            inline
            customer={target.customer}
            total={payment.total}
            merged={Boolean(target.mergedInvoice)}
            disabled={payment.isProcessing}
            onChange={setLoyalty}
          />
          {payment.canTogglePrint && (
            <label className="flex min-h-11 items-center gap-2 text-sm font-medium">
              <input
                type="checkbox"
                className="h-5 w-5"
                checked={payment.printInvoice}
                onChange={event => payment.setPrintInvoice(event.target.checked)}
              />
              {t('payment.print_invoice')}
            </label>
          )}
        </div>
      </div>

      <div className="ms-auto flex w-36 shrink-0 flex-col gap-0.5 xl:w-48">
        {payment.isShort && (
          <p role="status" className="text-xs font-medium text-amber-800">
            {t('payment.short_by', { amount: formatCurrency(payment.shortfall) })}
          </p>
        )}
        {payment.change > 0 && !payment.error && !payment.blockedReason && (
          <p role="status" className="text-base font-bold leading-tight text-gray-900">
            {t('payment.change_due', { amount: formatCurrency(payment.change) })}
          </p>
        )}
        {(payment.error || payment.blockedReason) && (
          <p role="alert" className="line-clamp-3 text-[11px] leading-tight text-red-700 xl:text-xs" title={payment.error || payment.blockedReason || undefined}>{payment.error || payment.blockedReason}</p>
        )}
        <Button
          ref={payKey}
          className="h-12 w-full px-2 text-lg font-bold"
          data-testid="classic-pay"
          disabled={!payment.canPay}
          onClick={() => void payment.pay()}
        >
          {payment.isProcessing
            ? t('payment.processing')
            : payment.isPreviewing
              ? t('common.loading')
              : t(payment.needsPrint ? 'payment.print_and_pay' : 'payment.pay')}
        </Button>
      </div>
    </section>
  );
}

/** Before the order is saved: the same keys, each of which sends first. */
function ReadyKeys({ amount, beforeTax, change, intent }: Pick<PaymentStripProps, 'amount' | 'beforeTax' | 'change'> & {
  intent: { current: Intent | null };
}) {
  const actions = useRegisterActions({ onPay: () => {} });
  const discountEnabled = usePOSStore(s => s.posProfile?.enable_discount === 1);
  const modes: string[] = usePOSStore(s => s.paymentModes);
  const cash = cashModeOf(modes);

  const start = async (wanted: Intent) => {
    intent.current = wanted;
    if (!(await actions.pay())) intent.current = null;
  };

  return (
    <section aria-label={t('pos_mode.classic.payment')} className={STRIP}>
      <Due amount={amount} note={beforeTax && amount > 0 ? t('register.before_tax') : undefined} />
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <div className={ROW}>
          {modes.map(mode => (
            <Button key={mode} variant="outline" className="h-11" disabled={!actions.canPay} onClick={() => void start({ mode })}>
              {mode}
            </Button>
          ))}
          {discountEnabled && (
            <Button variant="outline" className="h-11" disabled={!actions.canPay} onClick={() => void start({ discount: true })}>
              {t('payment.discount')}
            </Button>
          )}
        </div>
        {cash && (
          <div className={ROW} role="group" aria-label={t('payment.quick_cash')}>
            {quickCashAmounts(amount).map((value, index) => (
              <Button
                key={value}
                variant="secondary"
                className="h-11 min-w-16 px-2 font-bold xl:min-w-20 xl:px-4 tabular-nums"
                disabled={!actions.canPay}
                onClick={() => void start(index === 0 ? { mode: cash } : { mode: cash, amount: value })}
              >
                {index === 0 ? t('payment.exact') : formatCurrency(value)}
              </Button>
            ))}
          </div>
        )}
      </div>
      <p role="status" className="ms-auto max-w-48 shrink-0 text-sm text-gray-600">
        {actions.payBlockedReason ?? (actions.canPay ? t('pos_mode.classic.send_hint') : t('errors.empty_order'))}
      </p>
      {change > 0 && (
        <p role="status" data-testid="classic-change" className="text-2xl font-bold">
          {t('payment.change_due', { amount: formatCurrency(change) })}
        </p>
      )}
    </section>
  );
}

/** Always on screen. Pays the saved bill; before that, its keys send the order first. */
export function PaymentStrip({ amount, beforeTax, change, ...props }: PaymentStripProps) {
  const store = usePOSStore();
  const intent = useRef<Intent | null>(null);
  const saved = store.savedInvoice;

  if (!saved || saved.docstatus !== 0 || isCartDirty(store)) {
    return <ReadyKeys amount={amount} beforeTax={beforeTax} change={change} intent={intent} />;
  }
  return <LivePayment key={saved.name} target={payTargetFromSaved(saved, saved.table)} intent={intent} {...props} />;
}
