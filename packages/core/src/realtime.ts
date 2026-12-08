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
