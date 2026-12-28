/** Quantity display, matching the Sales Plan page (integers as-is, else one decimal). */
export const formatQty = (value: number | null | undefined): string => {
  if (value === null || value === undefined || Number.isNaN(value)) return '—';
  return Number.isInteger(value) ? String(value) : value.toFixed(1);
};

/** Production quantity, at most three decimals. */
export const roundQty = (value: number): number => Math.round(value * 1000) / 1000;
