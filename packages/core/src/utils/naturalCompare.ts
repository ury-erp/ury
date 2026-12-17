// Natural (numeric-aware) string comparison, matching the collation the
// legacy Vue POS already uses for table names (see urypos/src/stores/Table.js):
// Intl.Collator with numeric digit runs and case-insensitive base sensitivity.
const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' });

/**
 * Compares two strings for natural ordering: numeric runs compare by value
 * (T1 < T2 < T10) and letter case is ignored for ordering.
 *
 * Null and undefined are treated as empty strings and sort before any
 * non-empty value. When the collator considers both values equal (e.g. case
 * variants like 'T1' vs 't1'), a plain code-unit comparison breaks the tie so
 * the result is deterministic and antisymmetric; identical strings return 0.
 */
export function naturalCompare(a?: string | null, b?: string | null): number {
  const aValue = a ?? '';
  const bValue = b ?? '';
  const result = collator.compare(aValue, bValue);
  if (result !== 0) return result;
  if (aValue === bValue) return 0;
  return aValue < bValue ? -1 : 1;
}
