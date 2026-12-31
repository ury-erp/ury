import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { formatCurrency, getActiveCurrency, setActiveCurrency } from '@ury/core';
import { getCombinedPosProfile, getCurrencyInfo } from '../lib/pos-profile-api';
import { usePOSStore } from './pos-store';

vi.mock('../lib/pos-profile-api', async (importOriginal) => ({
  ...await importOriginal<any>(), getCurrencyInfo: vi.fn(), getCombinedPosProfile: vi.fn(),
}));

const profile = { name: 'P', currency: 'EUR', country: 'Example', custom_invoice_warning_time: 0,
  enable_payment_without_printing: 0, default_customer: null, order_type_customer_map: {} };
const metadata = { name: 'EUR', symbol: '€', symbol_on_right: 1, number_format: '#.###,##' };

describe('POS currency metadata revalidation', () => {
  beforeEach(() => {
    localStorage.clear(); sessionStorage.clear(); vi.clearAllMocks();
    setActiveCurrency(undefined);
    usePOSStore.setState({ currency: 'EUR', posProfile: null });
    vi.mocked(getCombinedPosProfile).mockResolvedValue(profile as any);
    vi.mocked(getCurrencyInfo).mockResolvedValue(metadata as any);
  });
  afterEach(() => { setActiveCurrency(undefined); vi.restoreAllMocks(); });

  it('fetches metadata despite a cached profile and legacy symbol', async () => {
    sessionStorage.setItem('posProfile', JSON.stringify(profile));
    localStorage.setItem('currencySymbol', '$');
    await usePOSStore.getState().fetchPosProfile();
    expect(getCurrencyInfo).toHaveBeenCalledWith('EUR');
    expect(getActiveCurrency()).toMatchObject({ code: 'EUR', symbol: '€', symbol_on_right: 1 });
    expect(formatCurrency(1234.5)).toBe('1.234,50 €');
    expect(localStorage.getItem('currencySymbol')).toBe('€');
  });

  it('picks up placement edits on revalidation', async () => {
    await usePOSStore.getState().fetchCurrencySymbol();
    vi.mocked(getCurrencyInfo).mockResolvedValue({ ...metadata, symbol: 'EUR', symbol_on_right: 0 } as any);
    await usePOSStore.getState().fetchCurrencySymbol();
    expect(formatCurrency(1)).toBe('EUR 1,00');
  });

  it('falls back to the current code if metadata cannot be loaded', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    setActiveCurrency({ code: 'USD', symbol: '$' });
    vi.mocked(getCurrencyInfo).mockRejectedValue(new Error('offline'));
    await usePOSStore.getState().fetchCurrencySymbol();
    expect(getActiveCurrency()).toEqual({ code: 'EUR' });
    expect(formatCurrency(1)).toBe('EUR 1');
  });

  it('ignores a response for a profile currency that has changed', async () => {
    let resolve!: (value: any) => void;
    vi.mocked(getCurrencyInfo).mockReturnValue(new Promise(r => { resolve = r; }));
    const pending = usePOSStore.getState().fetchCurrencySymbol();
    usePOSStore.setState({ currency: 'USD' });
    setActiveCurrency({ code: 'USD', symbol: '$' });
    resolve(metadata);
    await pending;
    expect(getActiveCurrency()?.code).toBe('USD');
  });
});
