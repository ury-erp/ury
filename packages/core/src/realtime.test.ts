import { beforeEach, describe, expect, it, vi } from 'vitest';

const { ioMock, socketMock } = vi.hoisted(() => ({
  ioMock: vi.fn(),
  socketMock: {
    on: vi.fn(),
    off: vi.fn(),
    io: { on: vi.fn(), off: vi.fn() },
  },
}));

vi.mock('socket.io-client', () => ({ io: ioMock }));

import {
  getRealtimeSocketUrl,
  INVOICE_PRINT_COMPLETED_EVENT,
  INVOICE_PRINT_FAILED_EVENT,
  subscribeInvoicePrintResult,
  subscribeKotPrintFailed,
  subscribeTableOccupancy,
} from './realtime';
import { TABLE_OCCUPANCY_EVENT } from './utils/tableOccupancy';

describe('table occupancy realtime subscription', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    ioMock.mockReturnValue(socketMock);
    vi.stubGlobal('window', {
      dev_server: 1,
      frappe: { boot: { sitename: 'g1v16.localhost', socketio_port: 9000 } },
      location: { protocol: 'http:', hostname: '127.0.0.1', port: '8000' },
    });
  });

  it('uses the Frappe socket port and cleans up event and reconnect listeners', async () => {
    const onUpdate = vi.fn();
    const onReconcile = vi.fn();

    expect(getRealtimeSocketUrl()).toBe('http://127.0.0.1:9000/g1v16.localhost');
    const unsubscribe = subscribeTableOccupancy(onUpdate, onReconcile);
    await vi.waitFor(() => expect(socketMock.on).toHaveBeenCalledWith(TABLE_OCCUPANCY_EVENT, onUpdate));

    expect(ioMock).toHaveBeenCalledWith(
      'http://127.0.0.1:9000/g1v16.localhost',
      { withCredentials: true },
    );
    expect(socketMock.io.on).toHaveBeenCalledWith('reconnect', onReconcile);

    unsubscribe();
    expect(socketMock.off).toHaveBeenCalledWith(TABLE_OCCUPANCY_EVENT, onUpdate);
    expect(socketMock.io.off).toHaveBeenCalledWith('reconnect', onReconcile);
  });
});

describe('bill print result realtime subscription', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    ioMock.mockReturnValue(socketMock);
    vi.stubGlobal('window', {
      dev_server: 1,
      frappe: { boot: { sitename: 'g1v16.localhost', socketio_port: 9000 } },
      location: { protocol: 'http:', hostname: '127.0.0.1', port: '8000' },
    });
  });

  it('listens for completed and failed bill prints and removes both listeners', async () => {
    const onCompleted = vi.fn();
    const onFailed = vi.fn();

    const unsubscribe = subscribeInvoicePrintResult(onCompleted, onFailed);
    await vi.waitFor(() =>
      expect(socketMock.on).toHaveBeenCalledWith(INVOICE_PRINT_FAILED_EVENT, onFailed),
    );
    expect(socketMock.on).toHaveBeenCalledWith(INVOICE_PRINT_COMPLETED_EVENT, onCompleted);
    expect(INVOICE_PRINT_COMPLETED_EVENT).toBe('invoice_print_completed');
    expect(INVOICE_PRINT_FAILED_EVENT).toBe('invoice_print_failed');

    unsubscribe();
    expect(socketMock.off).toHaveBeenCalledWith(INVOICE_PRINT_COMPLETED_EVENT, onCompleted);
    expect(socketMock.off).toHaveBeenCalledWith(INVOICE_PRINT_FAILED_EVENT, onFailed);
  });

  it('listens for failed kitchen ticket prints and removes the listener', async () => {
    const onFailed = vi.fn();

    const unsubscribe = subscribeKotPrintFailed(onFailed);
    await vi.waitFor(() => expect(socketMock.on).toHaveBeenCalledWith('kot_print_failed', onFailed));

    unsubscribe();
    expect(socketMock.off).toHaveBeenCalledWith('kot_print_failed', onFailed);
  });
});
