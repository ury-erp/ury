import { describe, expect, it, vi } from 'vitest';
import { getCombinedPosProfile } from './pos-profile-api';

const get = vi.hoisted(() => vi.fn());
vi.mock('@ury/core', () => ({ call: { get }, db: {} }));

describe('getCombinedPosProfile', () => {
  it('keeps the POS mode fields', async () => {
    get.mockImplementation(async (method: string) => ({
      message: method.endsWith('getPosProfile')
        ? {
            pos_profile: 'Main',
            custom_pos_mode: 'Tiles',
            custom_allow_pos_mode_change: 1,
            custom_pos_tile_layout: '{"tiles":[]}',
            custom_enable_cash_drawer: 1,
          }
        : { name: 'Main' },
    }));
    expect(await getCombinedPosProfile()).toMatchObject({
      custom_pos_mode: 'Tiles',
      custom_allow_pos_mode_change: 1,
      custom_pos_tile_layout: '{"tiles":[]}',
      custom_enable_cash_drawer: 1,
    });
  });
});
