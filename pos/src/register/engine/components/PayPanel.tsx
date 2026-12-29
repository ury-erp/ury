import React, { useState } from 'react';
import { formatCurrency } from '@ury/core';
import { Button, Input } from '@ury/ui';
import { DEFAULT_PAYMENT_MODE } from '../../../data/order-types';
import { t } from '../../../i18n';
import { LoyaltyRedeem } from '../gaps/LoyaltyRedeem';
import { quickCashAmounts, usePayment, type PaymentOptions } from '../usePayment';
import type { PayTarget } from '../types';

export interface PayPanelProps extends PaymentOptions {
  target: PayTarget;
}

const Panel: React.FC<PayPanelProps> = ({ target, ...options }) => {
  const [loyalty, setLoyalty] = useState({ points: 0, amount: 0 });
  const payment = usePayment(target, loyalty.points
    ? { ...options, loyaltyPoints: loyalty.points, loyaltyAmount: loyalty.amount }
    : options);
  const modes = payment.paymentModes;
  const cash = modes.includes(DEFAULT_PAYMENT_MODE) ? DEFAULT_PAYMENT_MODE : modes[0];
  const otherTotal = payment.payments
    .filter(entry => entry.mode_of_payment !== cash)
    .reduce((sum, entry) => sum + entry.amount, 0);
  const cashKeys = quickCashAmounts(Math.max(0, Math.round((payment.amountDue - otherTotal) * 100) / 100));

  return (
    <div className="space-y-3 [&_button]:min-h-11 [&_input]:min-h-11 [&_input[type=checkbox]]:min-h-0">
      <div className="flex items-baseline justify-between gap-2">
        <span className="text-sm font-medium text-gray-600">{t('payment.amount_due')}</span>
        <span className="text-2xl font-bold text-gray-900" data-testid="pay-amount-due">
          {formatCurrency(payment.amountDue)}
        </span>
      </div>

      {payment.discountEnabled && (
        <div className="space-y-1">
          <div className="flex gap-2">
            {(['percentage', 'amount'] as const).map(type => (
              <Button
                key={type}
                type="button"
                size="sm"
                className="min-w-11"
                variant={payment.discountType === type ? 'default' : 'outline'}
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
              type="number"
              size="sm"
              className="flex-1"
              aria-label={t('payment.discount')}
              data-discount-input
              value={payment.discountValue}
              disabled={payment.discountLocked || payment.isProcessing}
              placeholder={payment.discountType === 'amount'
                ? t('payment.discount_amount_placeholder')
                : t('payment.discount_placeholder')}
              onChange={event => payment.setDiscountValue(event.target.value)}
            />
            <Button
              type="button"
              size="sm"
              disabled={payment.discountLocked || payment.isProcessing || payment.isPreviewing}
              onClick={payment.applyDiscount}
            >
              {t('common.apply')}
            </Button>
          </div>
          {payment.discountLocked && (
            <p className="text-xs text-gray-500">{t('payment.merged_no_discount')}</p>
          )}
          {payment.appliedDiscount > 0 && (
            <div className="flex justify-between text-sm text-green-600">
              <span>{t('payment.discount')}</span>
              <span>-{formatCurrency(payment.appliedDiscount)}</span>
            </div>
          )}
        </div>
      )}

      <LoyaltyRedeem
        customer={target.customer}
        total={payment.total}
        merged={Boolean(target.mergedInvoice)}
        disabled={payment.isProcessing}
        onChange={setLoyalty}
      />

      <div className="space-y-2">
        {modes.map(mode => (
          <div key={mode} className="flex items-center gap-2">
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="w-28 justify-start"
              disabled={payment.isProcessing}
              onClick={() => payment.payWith(mode)}
            >
              {mode}
            </Button>
            <Input
              type="number"
              min="0"
              step="0.01"
              size="sm"
              className="flex-1"
              aria-label={mode}
              placeholder={t('payment.amount_placeholder')}
              value={payment.paymentInputs[mode] || ''}
              disabled={payment.isProcessing}
              onChange={event => payment.setPaymentInput(mode, event.target.value)}
              onFocus={event => {
                const field = event.currentTarget;
                payment.focusPaymentInput(mode);
                // Selected, so typing replaces the filled amount instead of adding digits to it.
                requestAnimationFrame(() => field.select());
              }}
              // The release of the focusing click must not drop the selection.
              onMouseUp={event => event.preventDefault()}
            />
          </div>
        ))}
      </div>

      {cash && cashKeys.length > 0 && (
        <div className="flex flex-wrap gap-2" role="group" aria-label={t('payment.quick_cash')}>
          {cashKeys.map((amount, index) => (
            <Button
              key={amount}
              type="button"
              variant="secondary"
              size="sm"
              disabled={payment.isProcessing}
              onClick={() => payment.setPaymentInput(cash, String(amount))}
            >
              {index === 0 ? t('payment.exact') : formatCurrency(amount)}
            </Button>
          ))}
        </div>
      )}

      {payment.isShort && (
        <p role="status" className="text-sm font-medium text-amber-700">
          {t('payment.short_by', { amount: formatCurrency(payment.shortfall) })}
        </p>
      )}
      {payment.change > 0 && (
        <p role="status" className="text-sm font-semibold text-yellow-700">
          {t('payment.change_due', { amount: formatCurrency(payment.change) })}
        </p>
      )}

      {payment.canTogglePrint && (
        <label className="flex items-center gap-2 text-sm font-medium text-gray-700">
          <input
            type="checkbox"
            className="h-4 w-4"
            checked={payment.printInvoice}
            onChange={event => payment.setPrintInvoice(event.target.checked)}
          />
          {t('payment.print_invoice')}
        </label>
      )}

      {(payment.error || payment.blockedReason) && (
        <p role="alert" className="text-sm text-red-700">{payment.error || payment.blockedReason}</p>
      )}

      <Button
        type="button"
        className="h-14 w-full text-lg"
        data-testid="pay-button"
        disabled={!payment.canPay}
        onClick={() => payment.pay()}
      >
        {payment.isProcessing
          ? t('payment.processing')
          : payment.isPreviewing
            ? t('common.loading')
            : payment.needsPrint ? t('payment.print_and_pay') : t('payment.pay')}
      </Button>
    </div>
  );
};

/** Inline payment for one bill. Entered amounts are dropped when the bill changes. */
export const PayPanel: React.FC<PayPanelProps> = props => <Panel key={props.target.invoice} {...props} />;

export default PayPanel;
