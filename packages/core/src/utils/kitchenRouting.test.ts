import { describe, expect, it } from 'vitest';
import { itemsNotSentToKitchen } from './kitchenRouting';

describe('itemsNotSentToKitchen', () => {
  it('returns the dishes the server reports', () => {
    expect(itemsNotSentToKitchen({ name: 'INV-1', items_not_sent_to_kitchen: ['Paneer'] })).toEqual(['Paneer']);
  });

  it.each([undefined, null, { status: 'Failure' }, { name: 'INV-1' }])('is empty for %o', (reply) => {
    expect(itemsNotSentToKitchen(reply)).toEqual([]);
  });
});
