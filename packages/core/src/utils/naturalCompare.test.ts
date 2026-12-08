import { describe, expect, it } from 'vitest';
import { naturalCompare } from './naturalCompare';

const sorted = (values: Array<string | null | undefined>) => [...values].sort(naturalCompare);

describe('naturalCompare', () => {
  it('orders table numbers naturally (T1 < T2 < T10)', () => {
    expect(sorted(['T10', 'T2', 'T1'])).toEqual(['T1', 'T2', 'T10']);
  });

  it('orders takeaway numbers naturally (Takeaway1 < Takeaway2 < Takeaway10)', () => {
    expect(sorted(['Takeaway10', 'Takeaway2', 'Takeaway1'])).toEqual(['Takeaway1', 'Takeaway2', 'Takeaway10']);
  });

  it('compares every numeric section, not just the first', () => {
    expect(sorted(['A1B10', 'A1B2', 'A10B1', 'A2B1'])).toEqual(['A1B2', 'A1B10', 'A2B1', 'A10B1']);
  });

  it('compares case-insensitively for ordering', () => {
    expect(naturalCompare('table2', 'Table10')).toBeLessThan(0);
    expect(naturalCompare('Table10', 'table2')).toBeGreaterThan(0);
    expect(sorted(['t3', 'T10', 't2'])).toEqual(['t2', 't3', 'T10']);
  });

  it('breaks collator ties deterministically instead of returning 0', () => {
    // With sensitivity: 'base' the collator treats these as equal; the
    // comparator must still return a stable, non-zero result.
    expect(naturalCompare('T1', 't1')).toBe(naturalCompare('T1', 't1'));
    expect(naturalCompare('T1', 't1')).not.toBe(0);
    expect(naturalCompare('t1', 'T1')).toBe(-naturalCompare('T1', 't1'));
    expect(naturalCompare('T1', 'T1')).toBe(0);
  });

  it('handles null and undefined as empty, sorting them first', () => {
    expect(naturalCompare(null, 'A')).toBeLessThan(0);
    expect(naturalCompare(undefined, 'A')).toBeLessThan(0);
    expect(naturalCompare('A', null)).toBeGreaterThan(0);
    expect(naturalCompare(null, null)).toBe(0);
    expect(naturalCompare(null, '')).toBe(0);
    expect(naturalCompare(undefined, null)).toBe(0);
    expect(sorted(['B1', null, 'A1', ''])).toEqual([null, '', 'A1', 'B1']);
  });
});
