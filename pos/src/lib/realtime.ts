import { useEffect, useRef } from 'react';
import { getGlobalSiteName, getRealtimeSocket } from '@ury/core';
import type { Socket } from 'socket.io-client';

export { getGlobalSiteName, getRealtimeSocket };

export type KotErrorPayload = Record<string, unknown>;

/**
 * Subscribes to the "kot_error_<branch>_<production>" realtime channel
 * (added by backend task B3) for the lifetime of the mounted component.
 *
 * NOTE: this is a distinct channel from "kot_update_...", which carries
 * incompatible payloads and must not be used here.
 */
export function useKotErrorChannel(
  branch: string,
  production: string,
  onError: (payload: KotErrorPayload) => void,
): void {
  useEffect(() => {
    if (!branch || !production) {
      return;
    }

    const channelName = `kot_error_${branch}_${production}`;
    let activeSocket: Socket | null = null;
    let cancelled = false;

    getRealtimeSocket()
      .then((s) => {
        if (cancelled) {
          return;
        }
        activeSocket = s;
        s.on(channelName, onError);
      })
      .catch((error) => {
        console.error('Failed to subscribe to KOT error channel:', error);
      });

    return () => {
      cancelled = true;
      activeSocket?.off(channelName, onError);
    };
  }, [branch, production, onError]);
}

/**
 * Subscribes to multiple KOT error channels (one per production unit).
 * Use this when a terminal needs to monitor errors from multiple production units.
 *
 * A single effect attaches/detaches every channel listener on the shared
 * socket, so the number of hook calls stays constant across renders no matter
 * how many production units are passed in (the array is typically empty on the
 * first render and populated once the fetch resolves).
 */
export function useKotErrorChannels(
  branch: string,
  productions: string[],
  onError: (payload: KotErrorPayload) => void,
): void {
  const onErrorRef = useRef(onError);

  useEffect(() => {
    onErrorRef.current = onError;
  }, [onError]);

  // Stable primitive dependency: the subscription must not tear down and
  // re-attach just because the caller passed a new array with the same items.
  const productionKey = productions.join(' ');

  useEffect(() => {
    const productionList = productionKey.split(' ').filter(Boolean);
    if (!branch || productionList.length === 0) {
      return;
    }

    const channelNames = productionList.map(
      (production) => `kot_error_${branch}_${production}`,
    );
    const handler = (payload: KotErrorPayload) => onErrorRef.current(payload);
    let activeSocket: Socket | null = null;
    let cancelled = false;

    getRealtimeSocket()
      .then((s) => {
        if (cancelled) {
          return;
        }
        activeSocket = s;
        channelNames.forEach((channelName) => s.on(channelName, handler));
      })
      .catch((error) => {
        console.error('Failed to subscribe to KOT error channels:', error);
      });

    return () => {
      cancelled = true;
      channelNames.forEach((channelName) => activeSocket?.off(channelName, handler));
    };
  }, [branch, productionKey]);
}
