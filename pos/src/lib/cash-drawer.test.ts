import { beforeEach, describe, expect, it, vi } from 'vitest';

const h = vi.hoisted(() => ({ load: vi.fn(), print: vi.fn(), sign: vi.fn() }));

vi.mock('@ury/core', () => ({ printWithQz: vi.fn(), loadQzPrinter: h.load, setUpQzSigning: h.sign }));
vi.mock('./invoice-api', () => ({}));
vi.mock('qz-tray', () => ({
  default: {
    printers: { getDefault: vi.fn(async () => 'receipt') },
    configs: { create: (printer: string) => ({ printer }) },
    print: h.print,
  },
}));

import { openCashDrawer } from './print';

const profile = { custom_enable_cash_drawer: 1, print_type: 'qz', qz_host: 'till' } as never;

beforeEach(() => vi.clearAllMocks());

describe('openCashDrawer', () => {
  it('sends a raw ESC p pulse', async () => {
    await openCashDrawer(profile);
    expect(h.load).toHaveBeenCalledWith('till');
    // The drawer can be the first QZ job of the day, before any bill set up signing.
    expect(h.sign.mock.invocationCallOrder[0]).toBeLessThan(h.load.mock.invocationCallOrder[0]);
    expect(h.print).toHaveBeenCalledWith({ printer: 'receipt' }, [expect.objectContaining({ type: 'raw', data: '1B700019FA' })]);
  });

  it('does nothing unless the drawer and QZ are both on', async () => {
    await openCashDrawer({ ...(profile as object), custom_enable_cash_drawer: 0 } as never);
    await openCashDrawer({ ...(profile as object), print_type: 'network' } as never);
    expect(h.load).not.toHaveBeenCalled();
  });

  it('logs a failure and never throws', async () => {
    const log = vi.spyOn(console, 'error').mockImplementation(() => {});
    h.print.mockRejectedValue(new Error('offline'));
    await expect(openCashDrawer(profile)).resolves.toBeUndefined();
    expect(log).toHaveBeenCalled();
  });
});
