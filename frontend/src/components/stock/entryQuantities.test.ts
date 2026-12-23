import { describe, expect, it } from 'vitest';
import { rowValue } from './entryQuantities';

const item = {
  item_code: 'Biryani',
  item_name: 'Biryani',
  item_group: 'Rice',
  uom: 'Nos',
  current_qty: 5,
  valuation_rate: 90,
  is_tracked: 0,
};

describe('rowValue', () => {
  it('values a correction by its difference at the warehouse rate', () => {
    expect(rowValue('correction', { ...item, wastage_rate: 80 }, '4')).toBe(-90);
  });

  it('values wastage at the BOM cost when the item has one', () => {
    expect(rowValue('wastage', item, '2')).toBe(180);
    expect(rowValue('wastage', { ...item, wastage_rate: 80 }, '2')).toBe(160);
  });
});
