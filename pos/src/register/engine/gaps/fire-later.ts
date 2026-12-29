import { create } from 'zustand';
import { v4 as uuidv4 } from 'uuid';
import type { OrderItem } from '../../../store/pos-store';
import { deviceKey, readJson, writeJson } from './device-key';

// "Fire later" lines never reach the server, so they are kept here per invoice.
const MAX_BILLS = 100;
type ByInvoice = Record<string, OrderItem[]>;

const storageKey = () => deviceKey('ury_pos_fire_later');

export const useFireLater = create<{ byInvoice: ByInvoice }>(() => ({
  byInvoice: readJson<ByInvoice>(storageKey(), {}),
}));

/** The lines a send or a totals preview may include. */
export const linesToSend = <T extends { fireLater?: boolean }>(lines: T[]): T[] =>
  lines.filter(line => !line.fireLater);

/** Replaces what is kept for the invoice with the later lines of `lines`. */
export function saveLater(invoice: string, lines: OrderItem[]): void {
  const current = useFireLater.getState().byInvoice;
  const later = lines.filter(line => line.fireLater && line.quantity > 0);
  if (later.length === 0 && !current[invoice]) return;
  const entries = Object.entries(current).filter(([name]) => name !== invoice);
  if (later.length > 0) entries.push([invoice, later]);
  const byInvoice = Object.fromEntries(entries.slice(-MAX_BILLS));
  useFireLater.setState({ byInvoice });
  writeJson(storageKey(), byInvoice);
}

/** `lines` as the server has them, plus the invoice's later lines. */
export function withLater(lines: OrderItem[], invoice: string): OrderItem[] {
  const later = useFireLater.getState().byInvoice[invoice];
  if (!later?.length) return lines;
  const taken = new Set(lines.flatMap(line => [line.uniqueId, line.reservationLineKey]));
  return [
    ...lines,
    ...later.map(line => {
      // A sent row can take the id a later line had.
      if (!taken.has(line.uniqueId) && !taken.has(line.reservationLineKey)) return line;
      const uniqueId = `${line.id}-later-${uuidv4().slice(0, 8)}`;
      return { ...line, uniqueId, reservationLineKey: uniqueId };
    }),
  ];
}
