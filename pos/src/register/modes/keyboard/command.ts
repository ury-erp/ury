import type { MenuItem } from '../../../store/pos-store';

export interface Command {
  /** `add` for "code" or "3*code"; `set` for "*3" (quantity of the selected line). */
  kind: 'add' | 'set';
  qty: number;
  term: string;
}

export function parseCommand(text: string): Command {
  const value = text.trim();
  const set = /^\*\s*(\d*\.?\d+)$/.exec(value);
  if (set) return { kind: 'set', qty: Number(set[1]), term: '' };
  const add = /^(\d*\.?\d+)\s*\*(.*)$/.exec(value);
  if (add) return { kind: 'add', qty: Number(add[1]), term: add[2].trim() };
  return { kind: 'add', qty: 1, term: value };
}

/** Exact code first, then codes that start with the term, then the other code or name matches. */
export function searchItems(items: MenuItem[], term: string): MenuItem[] {
  const q = term.trim().toLowerCase();
  if (!q) return items;
  const rank = (entry: MenuItem) => {
    const code = entry.item.toLowerCase();
    if (code === q) return 0;
    if (code.startsWith(q)) return 1;
    return code.includes(q) || entry.name.toLowerCase().includes(q) ? 2 : -1;
  };
  return items
    .map(entry => ({ entry, rank: rank(entry) }))
    .filter(match => match.rank >= 0)
    .sort((a, b) => a.rank - b.rank)
    .map(match => match.entry);
}

/**
 * What Enter adds. A number is an item code (often scanned), so it must match a
 * code exactly or be the start of only one: a partial hit must not add another item.
 */
export function pickItem(
  results: MenuItem[],
  term: string,
  highlight: number,
  moved: boolean,
): MenuItem | null {
  const q = term.trim().toLowerCase();
  if (moved) return results[highlight] ?? null;
  if (!q) return null;
  const exact = results.find(entry => entry.item.toLowerCase() === q);
  if (exact) return exact;
  if (!/^\d+$/.test(q)) return results[0] ?? null;
  const prefixed = results.filter(entry => entry.item.toLowerCase().startsWith(q));
  return prefixed.length === 1 ? prefixed[0] : null;
}
