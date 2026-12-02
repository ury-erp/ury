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

export interface MenuAvailabilityEventPayload {
  affected_items: string[];
  component_item: string;
  branch: string;
  department: string | null;
}

/**
 * Subscribes to the "menu_availability_update_<branch>" realtime channel
 * (published by H1's `publish_component_stock_fanout`, see
 * ury/ury/api/ury_bom_compiler.py) for the lifetime of the mounted component.
 *
 * Scoped per-branch: the channel name already filters to the current branch,
 * so callers only need to check `affected_items` against the item(s) they
 * render before triggering a `skipCache: true` refetch.
 *
 * Mirrors `useKotErrorChannel` above — if the socket never connects, drops,
 * or the subscribe call rejects, this silently no-ops (logs and returns)
 * rather than throwing, so menu tiles keep working without live updates.
 */
export function useMenuAvailabilityChannel(
  branch: string | undefined,
  onEvent: (payload: MenuAvailabilityEventPayload) => void,
): void {
  const onEventRef = useRef(onEvent);

  useEffect(() => {
    onEventRef.current = onEvent;
  }, [onEvent]);

  useEffect(() => {
    if (!branch) {
      return;
    }

    const channelName = `menu_availability_update_${branch}`;
    const handler = (payload: MenuAvailabilityEventPayload) => onEventRef.current(payload);
    let activeSocket: Socket | null = null;
    let cancelled = false;

    getRealtimeSocket()
      .then((s) => {
        if (cancelled) {
          return;
        }
        activeSocket = s;
        s.on(channelName, handler);
      })
      .catch((error) => {
        // Defensive: never let a failed/absent realtime connection break the
        // menu — it just keeps rendering whatever availability it last fetched.
        console.error('Failed to subscribe to menu availability channel:', error);
      });

    return () => {
      cancelled = true;
      activeSocket?.off(channelName, handler);
    };
  }, [branch]);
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
