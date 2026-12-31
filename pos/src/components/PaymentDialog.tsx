import React, { Suspense, useState, useEffect } from 'react';
import { X, Coins, Printer } from 'lucide-react';
import { usePOSStore } from '../store/pos-store';
import { formatCurrency, parseFrappeError } from '@ury/core';
import { Button, Input, Dialog, DialogContent, showToast } from '@ury/ui';
import { call } from '@ury/core';
import { DEFAULT_PAYMENT_MODE } from '../data/order-types';
import { t } from '../i18n';
import { printOrder } from '../lib/print';
import { resolvePrintFormat, type POSInvoice } from '../lib/invoice-api';
import { getRegisteredPaymentPanels } from '../lib/payment-panels';

// Loaded only when an installed app has registered a payment panel, so other sites do not download it.
const PaymentPanelSlot = React.lazy(() => import('./PaymentPanelSlot'));


interface PaymentDialogProps {
  order?: (Pick<POSInvoice, 'custom_merged_pos_invoice'> & { invoice_printed?: string | number }) | null;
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
  const { paymentModes, fetchPaymentModes, posProfile: storePosProfile, currencySymbol } = usePOSStore();
  const enablePaymentWithoutPrinting = Boolean(
    Number(storePosProfile?.enable_payment_without_printing) === 1 ||
    Number((storePosProfile as any)?.custom_enable_payment_without_printing) === 1
  );
  const [isProcessing, setIsProcessing] = useState(false);
  const [printInvoice, setPrintInvoice] = useState(enablePaymentWithoutPrinting);
  const [error, setError] = useState<string | null>(null);
  // Reopened orders keep their discount type: percentage wins, otherwise a fixed amount
  const initialDiscountType: 'percentage' | 'amount' =
    !discountPercentage && discountAmount && discountAmount > 0 ? 'amount' : 'percentage';
  const initialDiscountValue = discountPercentage
    ? String(discountPercentage)
    : (discountAmount && discountAmount > 0 ? String(discountAmount) : '');
  const [discountType, setDiscountType] = useState<'percentage' | 'amount'>(initialDiscountType);
  const [discountValue, setDiscountValue] = useState<string>(initialDiscountValue);
  const [appliedDiscount, setAppliedDiscount] = useState<number>(discountAmount || 0); // Only tracking transaction discount!
  // The discount value sent to the server: only what was applied, so the payment matches the total shown
  const [appliedDiscountValue, setAppliedDiscountValue] = useState<number | null>(
    initialDiscountValue ? parseFloat(initialDiscountValue) : null
  );
  const [paymentInputs, setPaymentInputs] = useState<{ [mode: string]: string }>({});
  // Payment panels registered by other apps (none by default). A panel that has put a discount on the draft invoice owns the
  // bill's discount: the cashier's own discount is off and make_invoice is not asked to change it.
  const [panels] = useState(getRegisteredPaymentPanels);
  const [panelDiscount, setPanelDiscount] = useState(0);
  const [panelRounded, setPanelRounded] = useState<number | null>(null);
  const [billCustomer, setBillCustomer] = useState(customer);
  const [panelPayload, setPanelPayload] = useState<Record<string, unknown>>({});
  const panelOwnsDiscount = panelDiscount > 0;

  useEffect(() => {
    fetchPaymentModes();
  }, [fetchPaymentModes]);

  // baseTotal represents the amount before any invoice-level discount (like pricing rule or manual discount)
  const baseTotal = grandTotal + (discountAmount || 0);

  const handleApplyDiscount = () => {
    const value = parseFloat(discountValue);
    if (isNaN(value) || value <= 0) {
      setError(t('errors.invalid_discount'));
      return;
    }
    if (discountType === 'percentage') {
      if (value > 100) {
        setError(t('errors.discount_exceeds_max'));
        return;
      }
      setAppliedDiscount((baseTotal * value) / 100);
    } else {
      if (value > baseTotal) {
        setError(t('errors.discount_amount_exceeds_total'));
        return;
      }
      setAppliedDiscount(value);
    }
    setAppliedDiscountValue(value);
    setError(null);
  };

  // Editing the value after Apply drops the applied discount until Apply is clicked again
  const handlePanelDiscount = ({ amount, roundedTotal }: { amount: number; roundedTotal?: number | null }) => {
    setPanelDiscount(amount > 0 ? amount : 0);
    setPanelRounded(amount > 0 && roundedTotal != null ? roundedTotal : null);
    if (amount > 0) {
      setAppliedDiscount(0);
      setAppliedDiscountValue(null);
      setDiscountValue('');
    }
  };

  const handlePanelPayload = (panel: string, payload: unknown) =>
    setPanelPayload((prev) => {
      const next = { ...prev };
      if (payload === undefined) delete next[panel];
      else next[panel] = payload;
      return next;
    });

  // Sent only when a panel handed something over; the request is otherwise exactly as before.
  const extensionFields = Object.keys(panelPayload).length > 0 ? { extension_payload: panelPayload } : {};
  const discountFields = panelOwnsDiscount
    ? { additionalDiscount: null }
    : { additionalDiscount: appliedDiscountValue, discountType };

  const handleDiscountValueChange = (value: string) => {
    setDiscountValue(value);
    if (appliedDiscountValue !== null && parseFloat(value) !== appliedDiscountValue) {
      setAppliedDiscount(0);
      setAppliedDiscountValue(null);
    }
  };

  const handleDiscountTypeChange = (type: 'percentage' | 'amount') => {
    if (type === discountType) return;
    setDiscountType(type);
    setDiscountValue('');
    setAppliedDiscount(0);
    setAppliedDiscountValue(null);
    setError(null);
  };

  // Order summary logic
  const subtotal = baseTotal;
  const adjustment = roundedTotal - grandTotal;
  const roundedAdjustment = Math.round(adjustment * 100) / 100;
  const showAdjustment = Math.abs(roundedAdjustment) > 0.001;
  const totalDiscount = panelOwnsDiscount ? panelDiscount : appliedDiscount;
  const discountedTotal = Math.max(0, subtotal - totalDiscount);
  // If discount is applied, round up; else, round normally. A panel's rounded total, when it gave one, is authoritative.
  const finalTotal =
    panelOwnsDiscount && panelRounded !== null
      ? panelRounded
      : totalDiscount > 0
        ? Math.ceil(discountedTotal)
        : Math.round(discountedTotal);

  // Calculate split payment total
  const payments = paymentModes
    .map((mode: any) => {
      const id = typeof mode === 'string' ? mode : mode.id;
      const amount = parseFloat(paymentInputs[id] || '');
      return amount > 0 ? { mode_of_payment: id, amount } : null;
    })
    .filter(Boolean);
  const paymentsTotal = payments.reduce((sum, p: any) => sum + p.amount, 0);
  const shortfall = finalTotal - paymentsTotal;
  const isShort = shortfall > 0.005;

  const finalAdjustment = finalTotal - discountedTotal;
  const roundedFinalAdjustment = Math.round(finalAdjustment * 100) / 100;
  const showFinalAdjustment = Math.abs(roundedFinalAdjustment) > 0.001;

  useEffect(()=>{
    const defaultPaymentModePresent=paymentModes.find((mode)=>mode===DEFAULT_PAYMENT_MODE)
    //only one payment mode should be present, then autofill the final amount, if not do not fill
    const otherPaymentModesNotEntered=Object.keys(paymentInputs).length<=1;
    if(finalTotal && paymentModes && DEFAULT_PAYMENT_MODE && defaultPaymentModePresent && otherPaymentModesNotEntered){
      //check if default payment mode is present in paymentModes
      setPaymentInputs((prev)=>({ 
        ...prev,
        [DEFAULT_PAYMENT_MODE]:String(finalTotal) 
      }))
    }
  },[finalTotal,paymentModes])

  // Helper to calculate remaining balance
  const getRemainingBalance = (currentId: string) => {
    const totalEntered = Object.entries(paymentInputs)
      .filter(([id]) => id !== currentId)
      .reduce((sum, [_, val]) => sum + (parseFloat(val) || 0), 0);
    return Math.max(0, finalTotal - totalEntered);
  };

  // Handler for input focus to auto-fill remaining balance
  const handlePaymentInputFocus = (id: string) => {
    setPaymentInputs(inputs => {
      // Only auto-fill if the field is empty or zero
      if (!inputs[id] || parseFloat(inputs[id]) === 0) {
        const remaining = getRemainingBalance(id);
        return { ...inputs, [id]: remaining > 0 ? String(remaining) : '' };
      }
      return inputs;
    });
  };

  const handlePayment = async () => {
    setIsProcessing(true);
    setError(null);
    try {
      const wasAlreadyPrinted = order ? String(order.invoice_printed) !== '0' : false;
      if (!enablePaymentWithoutPrinting && !wasAlreadyPrinted) {
        setError(t('errors.please_print_first'));
        showToast.error(t('errors.please_print_first'));
        setIsProcessing(false);
        return;
      }

      if (printInvoice) {
        // Step 1: Save draft invoice with discount and payment modes without submitting
        await call.post('ury.ury.doctype.ury_order.ury_order.make_invoice', {
          ...discountFields,
          cashier,
          customer: billCustomer,
          invoice,
          owner,
          payments,
          pos_profile: posProfile,
          table,
          submit_invoice: 0,
          ...extensionFields,
        });

        // Step 2: Print invoice with discount and payment modes included
        if (storePosProfile) {
          try {
            await printOrder({
              orderId: invoice,
              posProfile: storePosProfile,
              printFormat: resolvePrintFormat(order || {}, storePosProfile.print_format),
            });
          } catch (printErr: any) {
            console.error('Print failed:', printErr);
            const reason = printErr?.message || parseFrappeError(printErr) || 'Unknown error';
            setError(`${t('errors.print_failed', { reason })} ${t('payment.payment_not_processed')}`);
            showToast.error(`${t('errors.print_failed', { reason })} ${t('payment.payment_not_processed')}`);
            setIsProcessing(false);
            return;
          }
        }

        // Step 3: Print succeeded! Submit the invoice to finalize payment
        await call.post('ury.ury.doctype.ury_order.ury_order.submit_order_invoice', {
          invoice,
        });
      } else {
        await call.post('ury.ury.doctype.ury_order.ury_order.make_invoice', {
          ...discountFields,
          cashier,
          customer: billCustomer,
          invoice,
          owner,
          payments,
          pos_profile: posProfile,
          table,
          submit_invoice: 1,
          ...extensionFields,
        });
      }
      showToast.success(t('payment.success', { amount: formatCurrency(paymentsTotal) }));
      onClose();
      clearSelectedOrder();
      await fetchOrders();
    } catch (err) {
      console.error('Payment failed:', err);
      setError(parseFrappeError(err, t('errors.payment_failed')));
    } finally {
      setIsProcessing(false);
    }
  };

  return (
    <Dialog open={true} onOpenChange={onClose}>
      <DialogContent variant="xlarge" className="bg-white w-full max-w-4xl max-h-dialog-max-h flex flex-col md:flex-row p-0" showCloseButton={false}>
        {/* Left Column - Discount and Payment Mode */}
        <div className="md:w-1/2 p-6 border-b md:border-b-0 md:border-e border-border overflow-y-auto">
          <div className="flex justify-between items-center mb-6">
            <h2 className="text-2xl font-bold text-gray-900">{t('payment.title')}</h2>
            <Button
              onClick={onClose}
              variant="ghost"
              size="icon"
              className="p-2"
            >
              <X className="w-5 h-5" />
            </Button>
          </div>

          {panels.length > 0 && (
            <Suspense fallback={null}>
              <PaymentPanelSlot
                panels={panels}
                invoice={invoice}
                customer={billCustomer}
                disabled={isProcessing}
                onDiscount={handlePanelDiscount}
                onCustomer={setBillCustomer}
                onPayload={handlePanelPayload}
              />
            </Suspense>
          )}

          {/* Discount Section (conditional) */}
          {storePosProfile?.enable_discount === 1 && (
            <div className="space-y-4 mb-6">
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-lg font-semibold">
                  {t('payment.apply_discount')}
                </h3>
                <div className="flex gap-2">
                  <Button
                    type="button"
                    onClick={() => handleDiscountTypeChange('percentage')}
                    variant={discountType === 'percentage' ? 'default' : 'outline'}
                    size="sm"
                    aria-pressed={discountType === 'percentage'}
                    disabled={panelOwnsDiscount}
                  >
                    {t('payment.discount_type_percentage')}
                  </Button>
                  <Button
                    type="button"
                    onClick={() => handleDiscountTypeChange('amount')}
                    variant={discountType === 'amount' ? 'default' : 'outline'}
                    size="sm"
                    aria-pressed={discountType === 'amount'}
                    disabled={panelOwnsDiscount}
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
                  onChange={(e) => handleDiscountValueChange(e.target.value)}
                  placeholder={discountType === 'amount' ? t('payment.discount_amount_placeholder') : t('payment.discount_placeholder')}
                  size="sm"
                  className="flex-1"
                  disabled={panelOwnsDiscount}
                />
                <Button
                  onClick={handleApplyDiscount}
                  variant="default"
                  size="sm"
                  disabled={panelOwnsDiscount}
                >
                  {t('common.apply')}
                </Button>
              </div>
            </div>
          )}

          {/* Payment Methods Section - Split Payment */}
          <div className="space-y-4 mb-6">
            <h3 className="text-lg font-semibold">{t('payment.payment_methods')}</h3>
            <div className="grid grid-cols-1 gap-3">
              {paymentModes.map((mode: any) => {
                const id = typeof mode === 'string' ? mode : mode.id;
                return (
                  <div key={id} className="flex items-center gap-3">
                    <span className="w-24 font-medium">{typeof mode === 'string' ? mode : mode.name}</span>
                    <Input
                      type="number"
                      min="0"
                      step="0.01"
                      value={paymentInputs[id] || ''}
                      onChange={e => setPaymentInputs(inputs => ({ ...inputs, [id]: e.target.value }))}
                      onFocus={() => handlePaymentInputFocus(id)}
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
                {formatCurrency(paymentsTotal)} / {formatCurrency(finalTotal)}
                {paymentsTotal > finalTotal && (
                  <span className="text-yellow-700 font-semibold">
                    <Coins className="inline w-4 h-4 ms-1 text-yellow-500" />
                    <span className="text-yellow-500 font-bold ms-1">{formatCurrency(paymentsTotal - finalTotal)}</span>
                  </span>
                )}
              </span>
            </div>
            {isShort && (
              <p role="status" className="text-amber-700 text-sm font-medium">
                {t('payment.short_by', { amount: formatCurrency(shortfall) })}
              </p>
            )}
            {paymentsTotal > finalTotal && (
              <p className="text-yellow-700 text-sm font-medium">
                {t('payment.change_due', { amount: formatCurrency(paymentsTotal - finalTotal) })}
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
              {/* Discount put on the bill by a registered payment panel */}
              {panelOwnsDiscount && (
                <div className="flex justify-between text-green-600" data-testid="payment-panel-discount">
                  <span>{t('payment.discount')}</span>
                  <span dir="ltr">-{formatCurrency(panelDiscount)}</span>
                </div>
              )}
              {/* Adjustment (if any) */}
              {showFinalAdjustment && (
                <div className="flex justify-between text-blue-600">
                  <span>{t('payment.adjustment')}</span>
                  <span>{roundedFinalAdjustment > 0 ? '+' : ''}{formatCurrency(roundedFinalAdjustment)}</span>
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
          {enablePaymentWithoutPrinting && (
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

          {/* Payment Button */}
          <Button
            onClick={handlePayment}
            disabled={isProcessing || payments.length === 0}
            variant={isProcessing || payments.length === 0 ? "secondary" : "default"}
            className="w-full"
          >
            {isProcessing ? t('payment.processing') : t('payment.pay_button', { amount: formatCurrency(paymentsTotal > 0 ? paymentsTotal : finalTotal) })}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
};

export default PaymentDialog; 