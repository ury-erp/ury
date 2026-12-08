import { describe, expect, it, vi } from 'vitest';

// The shared naturalCompare lives in @ury/core. Until that export lands, fall
// back to the same contract (Intl.Collator numeric/base, deterministic
// null/empty and tie handling) so these tests run against identical semantics.
const { naturalCompareFallback } = vi.hoisted(() => {
  const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' });
  const naturalCompareFallback = (
    a: string | null | undefined,
    b: string | null | undefined,
  ): number => {
    const sa = a ?? '';
    const sb = b ?? '';
    if (sa === sb) return 0;
    if (sa === '') return -1;
    if (sb === '') return 1;
    const order = collator.compare(sa, sb);
    if (order !== 0) return order;
    return sa < sb ? -1 : 1;
  };
  return { naturalCompareFallback };
});

vi.mock('@ury/core', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@ury/core')>();
  return {
    ...actual,
    naturalCompare:
      (actual as { naturalCompare?: typeof naturalCompareFallback }).naturalCompare ??
      naturalCompareFallback,
  };
});

import {
  filterOperationalTables,
  formatMergedTableLabel,
  formatMergedTableLabelFromGroup,
  getMergeGroupMembers,
  getTableRenderGroups,
  isMergedTable,
  isOperationalTableVisible,
  isTableDisabled,
  parseMergedWith,
  sortTablesByMergeGroups,
} from './table-utils';
import type { Table } from './table-api';

const buildTable = (overrides: Partial<Table> = {}): Table => ({
  name: 'T-1',
  occupied: 0,
  latest_invoice_time: null,
  is_take_away: 0,
  restaurant_room: 'Main Hall',
  table_shape: 'Circle',
  merged_with: null,
  ...overrides,
});

describe('parseMergedWith', () => {
  it('returns [] for null/undefined/empty input', () => {
    expect(parseMergedWith(null)).toEqual([]);
    expect(parseMergedWith(undefined)).toEqual([]);
    expect(parseMergedWith('')).toEqual([]);
  });

  it('splits a comma-separated list and trims whitespace', () => {
    expect(parseMergedWith('T-2, T-3 ,T-4')).toEqual(['T-2', 'T-3', 'T-4']);
  });

  it('filters out empty segments from trailing/double commas', () => {
    expect(parseMergedWith('T-2,,T-3,')).toEqual(['T-2', 'T-3']);
  });
});

describe('isMergedTable', () => {
  it('is false when merged_with is empty/null', () => {
    expect(isMergedTable(buildTable({ merged_with: null }))).toBe(false);
    expect(isMergedTable(buildTable({ merged_with: '' }))).toBe(false);
  });

  it('is true when merged_with names at least one partner', () => {
    expect(isMergedTable(buildTable({ merged_with: 'T-2' }))).toBe(true);
  });
});

describe('table disabled visibility (operational floor grids)', () => {
  it('isTableDisabled is true only for disabled === 1', () => {
    expect(isTableDisabled(buildTable({ disabled: 1 }))).toBe(true);
    expect(isTableDisabled(buildTable({ disabled: 0 }))).toBe(false);
    // Rows fetched before the field existed carry no value -> operational.
    expect(isTableDisabled(buildTable({}))).toBe(false);
    expect(isTableDisabled(buildTable({ disabled: null }))).toBe(false);
  });

  it('hides a disabled table only while it is free', () => {
    expect(isOperationalTableVisible(buildTable({ occupied: 0, disabled: 1 }))).toBe(false);
    expect(isOperationalTableVisible(buildTable({ occupied: 0, disabled: 0 }))).toBe(true);
    expect(isOperationalTableVisible(buildTable({ occupied: 1, disabled: 1 }))).toBe(true);
    expect(isOperationalTableVisible(buildTable({ occupied: 0 }))).toBe(true);
  });

  it('filterOperationalTables keeps disabled occupied tables for settlement', () => {
    const enabled = buildTable({ name: 'T-1', disabled: 0 });
    const disabledFree = buildTable({ name: 'T-2', occupied: 0, disabled: 1 });
    const disabledOccupied = buildTable({ name: 'T-3', occupied: 1, disabled: 1 });

    expect(filterOperationalTables([enabled, disabledFree, disabledOccupied])).toEqual([
      enabled,
      disabledOccupied,
    ]);
  });
});

describe('getMergeGroupMembers', () => {
  it('returns just the table itself when it has no merge partners', () => {
    const t1 = buildTable({ name: 'T-1' });
    expect(getMergeGroupMembers(t1, [t1])).toEqual(['T-1']);
  });

  it('returns all directly merged partners, sorted', () => {
    const t1 = buildTable({ name: 'T-1', merged_with: 'T-2' });
    const t2 = buildTable({ name: 'T-2', merged_with: 'T-1' });
    expect(getMergeGroupMembers(t1, [t1, t2])).toEqual(['T-1', 'T-2']);
  });

  it('transitively follows the merge chain (A-B-C all in one group)', () => {
    const t1 = buildTable({ name: 'T-1', merged_with: 'T-2' });
    const t2 = buildTable({ name: 'T-2', merged_with: 'T-1,T-3' });
    const t3 = buildTable({ name: 'T-3', merged_with: 'T-2' });
    expect(getMergeGroupMembers(t1, [t1, t2, t3])).toEqual(['T-1', 'T-2', 'T-3']);
    // Symmetric: starting from any member of the group gives the same set.
    expect(getMergeGroupMembers(t3, [t1, t2, t3])).toEqual(['T-1', 'T-2', 'T-3']);
  });

  it('ignores a merge_with reference to a table not present in allTables', () => {
    const t1 = buildTable({ name: 'T-1', merged_with: 'T-GHOST' });
    expect(getMergeGroupMembers(t1, [t1])).toEqual(['T-1']);
  });

  it('returns merged members in natural order', () => {
    const t1 = buildTable({ name: 'T-1', merged_with: 'T-2,T-10' });
    const t2 = buildTable({ name: 'T-2', merged_with: 'T-1' });
    const t10 = buildTable({ name: 'T-10', merged_with: 'T-1' });

    expect(getMergeGroupMembers(t1, [t1, t2, t10])).toEqual(['T-1', 'T-2', 'T-10']);
  });
});

describe('formatMergedTableLabel', () => {
  it('returns an empty string when primary is falsy', () => {
    expect(formatMergedTableLabel(null)).toBe('');
    expect(formatMergedTableLabel(undefined)).toBe('');
  });

  it('returns just the primary name when there are no merged partners', () => {
    expect(formatMergedTableLabel('T-1', null)).toBe('T-1');
    expect(formatMergedTableLabel('T-1')).toBe('T-1');
  });

  it('joins primary + sorted partners with " + "', () => {
    expect(formatMergedTableLabel('T-1', 'T-3,T-2')).toBe('T-1 + T-2 + T-3');
  });

  it('sorts partners in natural order', () => {
    expect(formatMergedTableLabel('T-1', 'T-10,T-2')).toBe('T-1 + T-2 + T-10');
    expect(formatMergedTableLabel('Takeaway1', 'Takeaway10,Takeaway2')).toBe(
      'Takeaway1 + Takeaway2 + Takeaway10',
    );
  });
});

describe('formatMergedTableLabelFromGroup', () => {
  it('returns an empty string for an empty group', () => {
    expect(formatMergedTableLabelFromGroup([])).toBe('');
  });

  it('sorts and joins all members with " + ", regardless of input order', () => {
    expect(formatMergedTableLabelFromGroup(['T-3', 'T-1', 'T-2'])).toBe('T-1 + T-2 + T-3');
  });

  it('sorts members in natural order', () => {
    expect(formatMergedTableLabelFromGroup(['T-10', 'T-2', 'T-1'])).toBe('T-1 + T-2 + T-10');
  });
});

describe('getTableRenderGroups', () => {
  it('returns an empty array for an empty table list', () => {
    expect(getTableRenderGroups([])).toEqual([]);
  });

  it('puts each unmerged table in its own singleton group', () => {
    const t1 = buildTable({ name: 'T-1' });
    const t2 = buildTable({ name: 'T-2' });
    const groups = getTableRenderGroups([t1, t2]);
    expect(groups).toEqual([[t1], [t2]]);
  });

  it('groups merged tables together as one cluster, sorted by name', () => {
    const t2 = buildTable({ name: 'T-2', merged_with: 'T-1' });
    const t1 = buildTable({ name: 'T-1', merged_with: 'T-2' });
    const t3 = buildTable({ name: 'T-3' });
    const groups = getTableRenderGroups([t2, t1, t3]);

    expect(groups).toHaveLength(2);
    expect(groups.find((g) => g.length === 2)!.map((t) => t.name)).toEqual(['T-1', 'T-2']);
    expect(groups.find((g) => g.length === 1)!.map((t) => t.name)).toEqual(['T-3']);
  });

  it('orders clusters by their first (sorted) member name', () => {
    const tA = buildTable({ name: 'A-Table' });
    const tZ = buildTable({ name: 'Z-Table' });
    const groups = getTableRenderGroups([tZ, tA]);
    expect(groups.map((g) => g[0].name)).toEqual(['A-Table', 'Z-Table']);
  });

  it('orders clusters and members in natural order', () => {
    const t2 = buildTable({ name: 'T-2', merged_with: 'T-10' });
    const t10 = buildTable({ name: 'T-10', merged_with: 'T-2' });
    const t3 = buildTable({ name: 'T-3' });

    const groups = getTableRenderGroups([t3, t10, t2]);

    expect(groups.map((g) => g.map((t) => t.name))).toEqual([['T-2', 'T-10'], ['T-3']]);
  });
});

describe('sortTablesByMergeGroups', () => {
  it('flattens render groups back into a single ordered list', () => {
    const t2 = buildTable({ name: 'T-2', merged_with: 'T-1' });
    const t1 = buildTable({ name: 'T-1', merged_with: 'T-2' });
    const t3 = buildTable({ name: 'T-3' });

    const sorted = sortTablesByMergeGroups([t3, t2, t1]);

    expect(sorted.map((t) => t.name)).toEqual(['T-1', 'T-2', 'T-3']);
  });

  it('orders unmerged tables naturally (T-1 < T-2 < T-10)', () => {
    const t10 = buildTable({ name: 'T-10' });
    const t2 = buildTable({ name: 'T-2' });
    const t1 = buildTable({ name: 'T-1' });

    const sorted = sortTablesByMergeGroups([t10, t2, t1]);

    expect(sorted.map((t) => t.name)).toEqual(['T-1', 'T-2', 'T-10']);
  });

  it('orders takeaway tables naturally (Takeaway1 < Takeaway2 < Takeaway10)', () => {
    const tables = ['Takeaway10', 'Takeaway2', 'Takeaway1'].map((name) => buildTable({ name }));

    const sorted = sortTablesByMergeGroups(tables);

    expect(sorted.map((t) => t.name)).toEqual(['Takeaway1', 'Takeaway2', 'Takeaway10']);
  });

  it('compares every numeric section in a name', () => {
    const a10b1 = buildTable({ name: 'A-10-B-1' });
    const a2b9 = buildTable({ name: 'A-2-B-9' });
    const a2b10 = buildTable({ name: 'A-2-B-10' });

    const sorted = sortTablesByMergeGroups([a10b1, a2b10, a2b9]);

    expect(sorted.map((t) => t.name)).toEqual(['A-2-B-9', 'A-2-B-10', 'A-10-B-1']);
  });

  it('compares case-insensitively while keeping numeric order', () => {
    const lowerBig = buildTable({ name: 'a-2' });
    const upperSmall = buildTable({ name: 'A-10' });

    const sorted = sortTablesByMergeGroups([lowerBig, upperSmall]);

    expect(sorted.map((t) => t.name)).toEqual(['a-2', 'A-10']);
  });
});
