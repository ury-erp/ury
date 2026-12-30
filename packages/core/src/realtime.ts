import { io, type Socket } from 'socket.io-client';
import { TABLE_OCCUPANCY_EVENT, type TableOccupancyUpdate } from './utils/tableOccupancy';

let socket: Socket | null = null;
let socketPromise: Promise<Socket> | null = null;
let siteName = '';

export function getRealtimeSocketUrl(): string {
  const browserWindow = window as typeof window & {
    dev_server?: boolean;
    frappe?: { boot?: { sitename?: string; socketio_port?: string | number } };
  };
  const boot = browserWindow.frappe?.boot ?? {};
  const { protocol, hostname, port } = browserWindow.location;
  let host = `${protocol}//${hostname}`;

  if (browserWindow.dev_server && boot.socketio_port) {
    host += `:${boot.socketio_port}`;
  } else if (port) {
    host += `:${port}`;
  }

  siteName = boot.sitename ?? '';
  if (!siteName) {
    throw new Error('Site name is not available. Socket cannot be initialized.');
  }

  return `${host}/${siteName}`;
}

async function createSocket(): Promise<Socket> {
  const newSocket = io(getRealtimeSocketUrl(), { withCredentials: true });
  newSocket.on('connect_error', (error) => {
    console.error('Socket connection error:', error.message);
  });
  return newSocket;
}

export function getRealtimeSocket(): Promise<Socket> {
  if (socket) return Promise.resolve(socket);
  if (!socketPromise) {
    socketPromise = createSocket()
      .then((value) => {
        socket = value;
        return value;
      })
      .catch((error) => {
        socketPromise = null;
        throw error;
      });
  }
  return socketPromise;
}

export function getGlobalSiteName(): string {
  return siteName;
}

export function subscribeTableOccupancy(
  onUpdate: (payload: TableOccupancyUpdate) => void,
  onReconcile: () => void,
): () => void {
  let cancelled = false;
  let activeSocket: Socket | null = null;

  getRealtimeSocket()
    .then((value) => {
      if (cancelled) return;
      activeSocket = value;
      value.on(TABLE_OCCUPANCY_EVENT, onUpdate);
      value.io.on('reconnect', onReconcile);
    })
    .catch((error) => {
      console.error('Failed to subscribe to table occupancy updates:', error);
    });

  return () => {
    cancelled = true;
    activeSocket?.off(TABLE_OCCUPANCY_EVENT, onUpdate);
    activeSocket?.io.off('reconnect', onReconcile);
  };
}

/** Bill print job finished: CUPS reported COMPLETED (broadcast to every user). */
export const INVOICE_PRINT_COMPLETED_EVENT = 'invoice_print_completed';
/** Bill print job did not print: FAILED, CANCELED or UNKNOWN (sent only to the user who printed). */
export const INVOICE_PRINT_FAILED_EVENT = 'invoice_print_failed';

export interface InvoicePrintCompleted {
  invoice: string;
  restaurant_table?: string | null;
  print_job_id?: string;
}

export interface InvoicePrintFailed {
  invoice: string;
  restaurant_table?: string | null;
  print_job_id?: string;
  reason?: string | null;
  job_owner?: string;
}

/**
 * Subscribe to the outcome of network (CUPS) bill print jobs.
 *
 * With network printing the server marks the bill printed and frees the table
 * only when CUPS reports the job COMPLETED (`ury/ury/printing/finalizer.py`).
 * These events tell the UI how the job ended.
 */
export function subscribeInvoicePrintResult(
  onCompleted: (payload: InvoicePrintCompleted) => void,
  onFailed: (payload: InvoicePrintFailed) => void,
): () => void {
  let cancelled = false;
  let activeSocket: Socket | null = null;

  getRealtimeSocket()
    .then((value) => {
      if (cancelled) return;
      activeSocket = value;
      value.on(INVOICE_PRINT_COMPLETED_EVENT, onCompleted);
      value.on(INVOICE_PRINT_FAILED_EVENT, onFailed);
    })
    .catch((error) => {
      console.error('Failed to subscribe to bill print results:', error);
    });

  return () => {
    cancelled = true;
    activeSocket?.off(INVOICE_PRINT_COMPLETED_EVENT, onCompleted);
    activeSocket?.off(INVOICE_PRINT_FAILED_EVENT, onFailed);
  };
}

/**
 * Kitchen ticket print jobs that failed, sent only to the user whose order it
 * is. `message` is ready to show.
 */
export function subscribeKotPrintFailed(onFailed: (payload: { message: string }) => void): () => void {
  let cancelled = false;
  let activeSocket: Socket | null = null;

  getRealtimeSocket()
    .then((value) => {
      if (cancelled) return;
      activeSocket = value;
      value.on('kot_print_failed', onFailed);
    })
    .catch((error) => {
      console.error('Failed to subscribe to kitchen ticket print results:', error);
    });

  return () => {
    cancelled = true;
    activeSocket?.off('kot_print_failed', onFailed);
  };
}
