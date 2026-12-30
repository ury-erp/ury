import { call } from '@ury/core';

interface PaymentMode {
  mode_of_payment: string;
  opening_amount: number;
}

interface PaymentModeResponse {
  message: PaymentMode[];
}

export const getPaymentModes = async (posProfile?: string): Promise<string[]> => {
  // Check session storage first
  const cached = JSON.parse(sessionStorage.getItem('payment_modes') || 'null');
  if (cached?.modes && cached.posProfile === posProfile) {
    return cached.modes;
  }

  try {
    const response = await call.get<PaymentModeResponse>(
      "ury.ury_pos.api.getModeOfPayment",
      posProfile ? { pos_profile: posProfile } : undefined
    );

    const paymentModes = response.message.map((mode:PaymentMode) => mode.mode_of_payment);
    
    // Cache in session storage
    sessionStorage.setItem('payment_modes', JSON.stringify({ posProfile, modes: paymentModes }));
    
    return paymentModes;
  } catch (error) {
    console.error('Failed to fetch payment modes:', error);
    throw error;
  }
}; 

export type DiscountType = 'percentage' | 'amount';

export interface PaymentTotals {
  /** Bill total before the discount */
  subtotal: number;
  discount: number;
  /** Amount to collect, rounded by the server */
  payable: number;
}

/** The totals the server will save for this bill and discount. */
export async function getPaymentTotals(params: {
  invoice: string;
  pos_profile: string;
  table: string | null;
  additionalDiscount: number | null;
  discountType: DiscountType;
}): Promise<PaymentTotals> {
  const res = await call.get('ury.ury.doctype.ury_order.ury_order.get_payment_totals', params);
  return res.message;
}
