import { describe, expect, it } from 'vitest';
import { applyTableOccupancyUpdate } from './tableOccupancy';

const table = {
  name: 'T1',
  occupied: 0,
  latest_invoice_time: null,
  disabled: 0,
};

const update = {
  name: 'T1',
  occupied: 1,
  latest_invoice_time: '11:32:10.269023',
  restaurant: 'URY',
  restaurant_room: 'Ground Floor',
  branch: 'URY',
  disabled: 0,
};

describe('applyTableOccupancyUpdate', () => {
  it('updates only the affected table and preserves object identity for others', () => {
    const other = { ...table, name: 'T2' };
    const result = applyTableOccupancyUpdate([table, other], update);

    expect(result).toMatchObject({ found: true, changed: true });
    expect(result.tables[0]).toMatchObject({
      name: update.name,
      occupied: update.occupied,
      latest_invoice_time: update.latest_invoice_time,
      disabled: update.disabled,
    });
    expect(result.tables[1]).toBe(other);
  });

  it('clears occupancy and carries disabled state for immediate filtering', () => {
    const result = applyTableOccupancyUpdate(
      [{ ...table, occupied: 1, latest_invoice_time: '11:32:10', disabled: 1 }],
      { ...update, occupied: 0, latest_invoice_time: null, disabled: 1 },
    );

    expect(result.tables[0]).toMatchObject({ occupied: 0, latest_invoice_time: null, disabled: 1 });
  });

  it('returns the original array when the update is already applied', () => {
    const occupied = { ...table, ...update };
    const tables = [occupied];
    const result = applyTableOccupancyUpdate(tables, update);

    expect(result.tables).toBe(tables);
    expect(result.changed).toBe(false);
  });

  it('reports missing tables so the caller can reconcile once', () => {
    const result = applyTableOccupancyUpdate([table], { ...update, name: 'T2' });

    expect(result).toEqual({ tables: [table], found: false, changed: false });
  });

  it('ignores malformed payloads', () => {
    const result = applyTableOccupancyUpdate([table], { ...update, name: '' });

    expect(result).toEqual({ tables: [table], found: false, changed: false });
  });
});
