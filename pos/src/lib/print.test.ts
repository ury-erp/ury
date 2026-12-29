import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('@ury/core', () => ({ printWithQz: vi.fn() }));
vi.mock('./invoice-api', () => ({
  getBillPrintCopies: vi.fn(),
  getInvoicePrintHtml: vi.fn(),
  networkPrint: vi.fn(),
  selectNetworkPrinter: vi.fn(),
  updatePrintStatus: vi.fn(),
}));

import { openPrintWindow, PrintBlockedError, printOrder } from './print';
import { updatePrintStatus } from './invoice-api';

const posProfile = { print_type: 'socket', print_format: 'Bill' } as never;
const fakeWindow = () => ({ closed: false, opener: {}, location: { href: '' }, close: vi.fn() }) as unknown as Window;

describe('browser printing', () => {
  afterEach(() => vi.restoreAllMocks());

  it('navigates the window opened on the click and marks the bill printed', async () => {
    const win = fakeWindow();
    const open = vi.spyOn(window, 'open').mockReturnValue(win);
    const printWindow = openPrintWindow(posProfile);

    await printOrder({ orderId: 'INV-1', posProfile, printWindow });

    expect(open).toHaveBeenCalledTimes(1);
    expect(win.opener).toBeNull();
    expect(win.location.href).toContain('name=INV-1');
    expect(updatePrintStatus).toHaveBeenCalledWith('INV-1');
  });

  it('works without a pre-opened window', async () => {
    const win = fakeWindow();
    vi.spyOn(window, 'open').mockReturnValue(win);

    await printOrder({ orderId: 'INV-2', posProfile });

    expect(win.location.href).toContain('name=INV-2');
  });

  it('does not mark a blocked print as printed', async () => {
    vi.mocked(updatePrintStatus).mockClear();
    vi.spyOn(window, 'open').mockReturnValue(null);

    await expect(printOrder({ orderId: 'INV-3', posProfile })).rejects.toBeInstanceOf(PrintBlockedError);
    await expect(printOrder({ orderId: 'INV-3', posProfile, printWindow: null })).rejects.toBeInstanceOf(PrintBlockedError);
    expect(updatePrintStatus).not.toHaveBeenCalled();
  });
});
