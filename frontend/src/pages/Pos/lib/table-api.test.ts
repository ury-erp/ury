import { beforeEach, describe, expect, it, vi } from 'vitest';

// The shared naturalCompare lives in @ury/core; fall back to the same contract
// until that export lands (see table-utils.test.ts).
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

const getDocListMock = vi.fn();

vi.mock('@ury/core', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@ury/core')>();
  return {
    ...actual,
    db: {
      getDocList: (...args: unknown[]) => getDocListMock(...args),
    },
    call: { get: async () => ({ message: [{ name: 'Hall' }, { name: 'Patio' }] }) },
    naturalCompare:
      (actual as { naturalCompare?: typeof naturalCompareFallback }).naturalCompare ??
      naturalCompareFallback,
  };
});

import { getVacantTablesForBranch, getTableCount } from './table-api';
import type { Table } from './table-api';

const buildTable = (name: string, restaurant_room: string): Table =>
  ({
    name,
    restaurant_room,
    occupied: 0,
    latest_invoice_time: null,
    is_take_away: 0,
    table_shape: 'Square',
  }) as Table;

describe('getVacantTablesForBranch', () => {
  beforeEach(() => {
    getDocListMock.mockReset();
  });

  it('queries vacant tables for the branch ordered by room', async () => {
    getDocListMock.mockResolvedValueOnce([]);

    await getVacantTablesForBranch('Kozhikode');

    expect(getDocListMock).toHaveBeenCalledWith(
      'URY Table',
      expect.objectContaining({
        filters: [
          ['branch', '=', 'Kozhikode'],
          ['occupied', '=', 0],
          ['restaurant_room', 'in', ['Hall', 'Patio']],
        ],
        orderBy: { field: 'restaurant_room', order: 'asc' },
      }),
    );
  });

  it('sorts by room first, then table name in natural order', async () => {
    getDocListMock.mockResolvedValueOnce([
      buildTable('T-10', 'Hall'),
      buildTable('T-2', 'Hall'),
      buildTable('Z-1', 'Patio'),
      buildTable('T-1', 'Hall'),
    ]);

    const result = await getVacantTablesForBranch('Kozhikode');

    expect(result.map((t) => `${t.restaurant_room}/${t.name}`)).toEqual([
      'Hall/T-1',
      'Hall/T-2',
      'Hall/T-10',
      'Patio/Z-1',
    ]);
  });

  it('excludes the given table from the results', async () => {
    getDocListMock.mockResolvedValueOnce([
      buildTable('T-1', 'Hall'),
      buildTable('T-2', 'Hall'),
    ]);

    const result = await getVacantTablesForBranch('Kozhikode', 'T-1');

    expect(result.map((t) => t.name)).toEqual(['T-2']);
  });

  it('strictly excludes disabled tables from the results', async () => {
    getDocListMock.mockResolvedValueOnce([
      buildTable('T-1', 'Hall'),
      { ...buildTable('T-2', 'Hall'), disabled: 1 },
      { ...buildTable('T-3', 'Patio'), disabled: 1 },
    ]);

    const result = await getVacantTablesForBranch('Kozhikode');

    expect(result.map((t) => t.name)).toEqual(['T-1']);
  });

  it('treats a missing disabled field as enabled (pre-migration sites)', async () => {
    getDocListMock.mockResolvedValueOnce([
      buildTable('T-1', 'Hall'),
      buildTable('T-2', 'Hall'),
    ]);

    const result = await getVacantTablesForBranch('Kozhikode');

    expect(result.map((t) => t.name)).toEqual(['T-1', 'T-2']);
  });
});

describe('getTableCount (room badges match the operational floor grid)', () => {
  beforeEach(() => {
    getDocListMock.mockReset();
  });

  it('counts free and occupied tables when none are disabled', async () => {
    getDocListMock.mockResolvedValueOnce([
      { name: 'T-1', occupied: 0 },
      { name: 'T-2', occupied: 1 },
    ]);

    await expect(getTableCount('Hall')).resolves.toBe(2);
  });

  it('excludes disabled free tables but keeps disabled occupied tables', async () => {
    getDocListMock.mockResolvedValueOnce([
      { name: 'T-1', occupied: 0 },
      { name: 'T-2', occupied: 0, disabled: 1 },
      { name: 'T-3', occupied: 1, disabled: 1 },
    ]);

    await expect(getTableCount('Hall')).resolves.toBe(2);
  });

  it('treats a missing disabled field as enabled (pre-migration sites)', async () => {
    getDocListMock.mockResolvedValueOnce([{ name: 'T-1', occupied: 0 }]);

    await expect(getTableCount('Hall')).resolves.toBe(1);
  });

  it('requests occupied/disabled fields for the room', async () => {
    getDocListMock.mockResolvedValueOnce([]);

    await getTableCount('Hall', 'Kozhikode');

    expect(getDocListMock).toHaveBeenCalledWith(
      'URY Table',
      expect.objectContaining({
        fields: expect.arrayContaining(['occupied', 'disabled']),
        filters: [
          ['restaurant_room', '=', 'Hall'],
          ['branch', '=', 'Kozhikode'],
        ],
      }),
    );
  });
});
