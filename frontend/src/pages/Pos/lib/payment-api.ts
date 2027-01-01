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