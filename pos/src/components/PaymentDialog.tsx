import React, { useState } from 'react';
import { X, Coins, Printer } from 'lucide-react';
import { formatCurrency } from '@ury/core';
import { Button, Input, Dialog, DialogContent } from '@ury/ui';
import { t } from '../i18n';
import { type POSInvoice } from '../lib/invoice-api';
import { LoyaltyRedeem } from '../register/engine/gaps/LoyaltyRedeem';
import { usePayment } from '../register/engine/usePayment';

interface PaymentDialogProps {
  order?: (Pick<POSInvoice, 'custom_merged_pos_invoice'> & {
    invoice_printed?: string | number;
    custom_bill_changed_after_print?: string | number;
  }) | null;
  onClose: () => void;
  grandTotal: number;
  roundedTotal: number;
  invoice: string;
  customer: string;
  posProfile: string;
  table: string | null;
  tableLabel?: string | null;
  cashier: string;
  owner: string;
  fetchOrders: () => Promise<void>;
  clearSelectedOrder: () => void;
  discountPercentage?: number;
  discountAmount?: number;
}

const PaymentDialog: React.FC<PaymentDialogProps> = ({
  order,
  onClose,
  grandTotal,
  roundedTotal,
  invoice,
  customer,
  posProfile,
  table,
  tableLabel,
  cashier,
  owner,
  fetchOrders,
  clearSelectedOrder,
  discountPercentage,
  discountAmount
}) => {
  const [loyalty, setLoyalty] = useState({ points: 0, amount: 0 });
  const {
    paymentModes,
    currencySymbol,
    discountEnabled,
    discountLocked,
    discountType,
    setDiscountType,
    discountValue,
    setDiscountValue,
    applyDiscount,
    appliedDiscount,
    isPreviewing,
    subtotal,
    adjustment,
    total: finalTotal,
    amountDue,
    paymentInputs,
    setPaymentInput,
    focusPaymentInput,
    paymentsTotal,
    shortfall,
    isShort,
    canTogglePrint,
    printInvoice,
    setPrintInvoice,
    needsPrint,
    blockedReason,
    canPay,
    isProcessing,
    error,
    pay,
  } = usePayment(
    {
      invoice,
      customer,
      table,
      tableLabel,
      grandTotal,
      roundedTotal,
      discountPercentage,
      discountAmount,
      printed: order ? String(order.invoice_printed) !== '0' : false,
      changedAfterPrint: Number(order?.custom_bill_changed_after_print) === 1,
      mergedInvoice: order?.custom_merged_pos_invoice || null,
    },
    {
      posProfile,
      cashier,
      owner,
      loyaltyPoints: loyalty.points,
      loyaltyAmount: loyalty.amount,
      onPaid: async () => {
        onClose();
        clearSelectedOrder();
        await fetchOrders();
      },
    },
  );
  // Closing mid-payment would hide its outcome.
  const close = () => {
    if (!isProcessing) onClose();
  };
  const showAdjustment = Math.abs(adjustment) > 0.001;

  return (
    <Dialog open={true} onOpenChange={close}>
      <DialogContent variant="xlarge" className="bg-white w-full max-w-4xl max-h-dialog-max-h flex flex-col md:flex-row p-0" showCloseButton={false}>
        {/* Left Column - Discount and Payment Mode */}
        <div className="md:w-1/2 p-6 border-b md:border-b-0 md:border-e border-border overflow-y-auto">
          <div className="flex justify-between items-center mb-6">
            <h2 className="text-2xl font-bold text-gray-900">{t('payment.title')}</h2>
            <Button
              onClick={close}
              disabled={isProcessing}
              variant="ghost"
              size="icon"
              className="p-2"
            >
              <X className="w-5 h-5" />
            </Button>
          </div>

          {/* Discount Section (conditional) */}
          {discountEnabled && (
            <div className="space-y-4 mb-6">
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-lg font-semibold">
                  {t('payment.apply_discount')}
                </h3>
                <div className="flex gap-2">
                  <Button
                    type="button"
                    onClick={() => setDiscountType('percentage')}
                    disabled={discountLocked}
                    variant={discountType === 'percentage' ? 'default' : 'outline'}
                    size="sm"
                    aria-pressed={discountType === 'percentage'}
                  >
                    {t('payment.discount_type_percentage')}
                  </Button>
                  <Button
                    type="button"
                    onClick={() => setDiscountType('amount')}
                    disabled={discountLocked}
                    variant={discountType === 'amount' ? 'default' : 'outline'}
                    size="sm"
                    aria-pressed={discountType === 'amount'}
                    aria-label={t('payment.discount_type_amount')}
                    title={t('payment.discount_type_amount')}
                  >
                    {currencySymbol || t('payment.discount_type_amount')}
                  </Button>
                </div>
              </div>
              <div className="flex gap-2">
                <Input
                  type="number"
                  value={discountValue}
                  onChange={(e) => setDiscountValue(e.target.value)}
                  disabled={discountLocked}
                  placeholder={discountType === 'amount' ? t('payment.discount_amount_placeholder') : t('payment.discount_placeholder')}
                  size="sm"
                  className="flex-1"
                />
                <Button
                  onClick={applyDiscount}
                  disabled={discountLocked || isPreviewing}
                  variant="default"
                  size="sm"
                >
                  {t('common.apply')}
                </Button>
              </div>
              {discountLocked && (
                <p className="text-xs text-gray-500">{t('payment.merged_no_discount')}</p>
              )}
            </div>
          )}

          <div className="mb-6 empty:hidden">
            <LoyaltyRedeem
              customer={customer}
              total={finalTotal}
              merged={Boolean(order?.custom_merged_pos_invoice)}
              disabled={isProcessing}
              onChange={setLoyalty}
            />
          </div>

          {/* Payment Methods Section - Split Payment */}
          <div className="space-y-4 mb-6">
            <h3 className="text-lg font-semibold">{t('payment.payment_methods')}</h3>
            <div className="grid grid-cols-1 gap-3">
              {paymentModes.map((id) => {
                return (
                  <div key={id} className="flex items-center gap-3">
                    <span className="w-24 font-medium">{id}</span>
                    <Input
                      type="number"
                      min="0"
                      step="0.01"
                      value={paymentInputs[id] || ''}
                      onChange={e => setPaymentInput(id, e.target.value)}
                      onFocus={() => focusPaymentInput(id)}
                      placeholder={t('payment.amount_placeholder')}
                      className="flex-1"
                      size="sm"
                      disabled={isProcessing}
                    />
                  </div>
                );
              })}
            </div>
            <div className="flex justify-between mt-2 text-sm">
              <span className="font-medium">{t('payment.total_entered')}</span>
              <span className={`${isShort ? 'text-amber-700' : 'text-green-600'} font-semibold flex items-center gap-1`}>
                {formatCurrency(paymentsTotal)} / {formatCurrency(amountDue)}
                {paymentsTotal > amountDue && (
                  <span className="text-yellow-700 font-semibold">
                    <Coins className="inline w-4 h-4 ms-1 text-yellow-500" />
                    <span className="text-yellow-500 font-bold ms-1">{formatCurrency(paymentsTotal - amountDue)}</span>
                  </span>
                )}
              </span>
            </div>
            {isShort && (
              <p role="status" className="text-amber-700 text-sm font-medium">
                {t('payment.short_by', { amount: formatCurrency(shortfall) })}
              </p>
            )}
            {paymentsTotal > amountDue && (
              <p className="text-yellow-700 text-sm font-medium">
                {t('payment.change_due', { amount: formatCurrency(paymentsTotal - amountDue) })}
              </p>
            )}
          </div>
        </div>

        {/* Right Column - Order Summary and Pay Button */}
        <div className="md:w-1/2 p-6 overflow-y-auto">
          {/* Error Message */}
          {error && (
            <div className="mb-4 p-3 bg-red-50 border border-red-200 rounded-lg">
              <p className="text-red-700 text-sm">{error}</p>
            </div>
          )}

          {/* Order Summary */}
          <div className="space-y-3 mb-6">
            <h3 className="text-lg font-semibold">{t('payment.order_summary')}</h3>
            {tableLabel && (
              <div className="flex justify-between text-sm">
                <span className="text-gray-600">{t('tables.table_name')}</span>
                <span className="font-medium">{tableLabel}</span>
              </div>
            )}
            <div className="space-y-2 text-sm">
              {/* Subtotal (Grand Total) */}
              <div className="flex justify-between">
                <span className="text-gray-600">{t('payment.subtotal')}</span>
                <span>{formatCurrency(subtotal)}</span>
              </div>
              {/* Discount */}
              {appliedDiscount > 0 && (
                <div className="flex justify-between text-green-600">
                  <span>{t('payment.discount')}</span>
                  <span>-{formatCurrency(appliedDiscount)}</span>
                </div>
              )}
              {/* Adjustment (if any) */}
              {showAdjustment && (
                <div className="flex justify-between text-blue-600">
                  <span>{t('payment.adjustment')}</span>
                  <span>{adjustment > 0 ? '+' : ''}{formatCurrency(adjustment)}</span>
                </div>
              )}
              {/* Final Total (Rounded) */}
              <div className="border-t pt-2">
                <div className="flex justify-between font-semibold text-lg">
                  <span>{t('payment.total')}</span>
                  <span>{formatCurrency(finalTotal)}</span>
                </div>
              </div>
            </div>
          </div>

          {/* Print Invoice Checkbox */}
          {canTogglePrint && (
            <div className="mb-4 flex items-center gap-2">
              <input
                id="print-invoice-checkbox"
                type="checkbox"
                checked={printInvoice}
                onChange={(e) => setPrintInvoice(e.target.checked)}
                className="h-4 w-4 rounded border-gray-300 text-blue-600 focus:ring-blue-500 cursor-pointer"
              />
              <label
                htmlFor="print-invoice-checkbox"
                className="text-sm font-medium text-gray-700 cursor-pointer select-none flex items-center gap-1.5"
              >
                <Printer className="w-4 h-4 text-gray-500" />
                {t('payment.print_invoice')}
              </label>
            </div>
          )}

          {blockedReason && (
            <p role="alert" className="mb-2 text-sm text-red-700">{blockedReason}</p>
          )}

          {/* Payment Button */}
          <Button
            onClick={() => pay()}
            disabled={!canPay}
            variant={canPay ? "default" : "secondary"}
            className="w-full"
          >
            {isProcessing
              ? t('payment.processing')
              : isPreviewing
              ? t('common.loading')
              : t(needsPrint ? 'payment.print_and_pay_button' : 'payment.pay_button', {
                  amount: formatCurrency(paymentsTotal > 0 ? paymentsTotal : amountDue),
                })}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
};

export default PaymentDialog; 