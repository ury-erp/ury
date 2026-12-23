import { DepartmentItem, EntryItem } from '../../services/departmentStockEntry';

export type EntryKind = 'wastage' | 'correction';

/** Text typed per item code. Blank means "not entered", never zero: a zero
 * count would write off all of that item's stock. */
export type EntryValues = Record<string, string>;

export const isEntered = (values: EntryValues, itemCode: string) => Boolean(values[itemCode]?.trim());

export function isValidQuantity(kind: EntryKind, text: string): boolean {
  const qty = Number(text);
  return Number.isFinite(qty) && (kind === 'correction' ? qty >= 0 : qty > 0);
}

export function collectEntries(items: DepartmentItem[], values: EntryValues): EntryItem[] {
  return items
    .filter((item) => isEntered(values, item.item_code))
    .map((item) => ({ item_code: item.item_code, qty: Number(values[item.item_code]) }));
}

/** Value of one row: what is wasted, or how much the count changes stock value. */
export function rowValue(kind: EntryKind, item: DepartmentItem, text: string): number {
  const qty = Number(text);
  if (kind === 'wastage') return qty * (item.wastage_rate ?? item.valuation_rate ?? 0);
  return (qty - (item.current_qty || 0)) * (item.valuation_rate || 0);
}

/** Up to three decimals, without floating point noise such as 0.30000000000000004. */
export const formatQty = (value: number) => String(Math.round((value || 0) * 1000) / 1000);
