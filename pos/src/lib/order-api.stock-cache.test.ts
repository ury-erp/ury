import { beforeEach, describe, expect, it, vi } from 'vitest';
import { call } from '@ury/core';
import { getItemAvailability, invalidateAvailabilityCache } from './availability-api';
import { cancelOrder, reduceOrderItemQty, syncOrder } from './order-api';

vi.mock('@ury/core', () => ({ call: { get: vi.fn(), post: vi.fn() } }));

const params = { item_code: 'PIZZA', branch: 'B', company: 'C' };
const serverHas = (available_qty: number) =>
  vi.mocked(call.get).mockResolvedValue({ message: { available_qty } });
const shownQty = async () => (await getItemAvailability(params)).available_qty;

describe('stock cache after order writes', () => {
  beforeEach(async () => {
    vi.clearAllMocks();
    invalidateAvailabilityCache();
    vi.mocked(call.post).mockResolvedValue({ message: {} });
    serverHas(80);
    await shownQty();
    serverHas(78);
  });

  it('keeps the cached figure until an order is written', async () => {
    expect(await shownQty()).toBe(80);
  });

  it.each([
    ['sending an order', () => syncOrder({} as never)],
    ['cancelling an order', () => cancelOrder('INV-1', 'reason')],
    ['reducing an item', () => reduceOrderItemQty('INV-1', 'row-1', 0)],
  ])('reads fresh stock after %s', async (_label, write) => {
    await write();
    expect(await shownQty()).toBe(78);
  });

  it('reads fresh stock after a rejected order', async () => {
    vi.mocked(call.post).mockRejectedValue(new Error('Insufficient capacity'));
    await expect(syncOrder({} as never)).rejects.toThrow('Insufficient capacity');
    expect(await shownQty()).toBe(78);
  });
});
