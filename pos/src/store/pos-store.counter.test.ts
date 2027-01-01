import { describe, it, expect, vi, beforeEach } from 'vitest';
import { usePOSStore } from './pos-store';
import { getCombinedPosProfile } from '../lib/pos-profile-api';
import { getPaymentModes } from '../lib/payment-api';

vi.mock('../lib/pos-profile-api', () => ({
  getCombinedPosProfile: vi.fn(),
  getCurrencyInfo: vi.fn().mockResolvedValue({ symbol: 'Rs' }),
}));
vi.mock('../lib/payment-api', () => ({ getPaymentModes: vi.fn().mockResolvedValue(['Card']) }));
vi.mock('../lib/menu-api', () => ({
  getRestaurantMenu: vi.fn().mockResolvedValue([]),
  getAggregatorMenu: vi.fn(),
}));

const profile = (name: string) => ({ name, branch: 'B', country: 'India' }) as any;

describe('pos-store counter', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    sessionStorage.clear();
    usePOSStore.setState({ posProfile: profile('C1') });
  });

  it('runs on the loaded counter with its payment modes', async () => {
    vi.mocked(getCombinedPosProfile).mockResolvedValue(profile('C2'));

    await usePOSStore.getState().selectCounter('C2');

    expect(getCombinedPosProfile).toHaveBeenCalledWith('C2');
    expect(usePOSStore.getState().posProfile?.name).toBe('C2');
    expect(JSON.parse(sessionStorage.getItem('posProfile')!).name).toBe('C2');
    expect(getPaymentModes).toHaveBeenCalledWith('C2');
  });

  it('is not undone by a profile read still in flight', async () => {
    let answerDefault!: (value: any) => void;
    vi.mocked(getCombinedPosProfile).mockImplementation((name) =>
      name ? Promise.resolve(profile(name)) : new Promise((resolve) => { answerDefault = resolve; }),
    );

    const reading = usePOSStore.getState().fetchPosProfile();
    await usePOSStore.getState().selectCounter('C2');
    answerDefault(profile('C1'));
    await reading;

    expect(usePOSStore.getState().posProfile?.name).toBe('C2');
  });
});
