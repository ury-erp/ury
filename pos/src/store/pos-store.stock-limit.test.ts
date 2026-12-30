import { beforeEach, describe, expect, it, vi } from 'vitest';
import { usePOSStore } from './pos-store';
import { getItemAvailability } from '../lib/availability-api';
import { showToast } from '@ury/ui';

vi.mock('../lib/availability-api', () => ({ getItemAvailability: vi.fn() }));
vi.mock('@ury/ui', () => ({ showToast: { error: vi.fn() } }));

const biryani = { id: 'BIRYANI', item: 'BIRYANI', name: 'Biryani', price: 250, quantity: 1 } as any;
const row = { item_code: 'BIRYANI', item_name: 'Biryani', qty: 2, rate: 250, name: 'row-1' } as any;

const stock = (available_qty: number | null) =>
  vi.mocked(getItemAvailability).mockResolvedValue({ available_qty } as any);
const qty = () => usePOSStore.getState().activeOrders.reduce((sum, line) => sum + line.quantity, 0);
const add = (quantity = 1, replace?: string) =>
  usePOSStore.getState().addToOrder({ ...biryani, quantity }, replace);

describe('cart stock limit', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    usePOSStore.setState({
      activeOrders: [],
      savedQtyByItem: {},
      isUpdatingOrder: false,
      orderId: null,
      posProfile: { branch: 'B', company: 'C' } as any,
    });
  });

  it('stops repeated card taps at the available quantity', async () => {
    stock(1);
    await Promise.all([add(), add(), add()]);
    expect(qty()).toBe(1);
    expect(showToast.error).toHaveBeenCalledTimes(2);
  });

  it('refuses a quantity increase past the available quantity', async () => {
    stock(1);
    await add();
    const { uniqueId } = usePOSStore.getState().activeOrders[0];
    await usePOSStore.getState().updateQuantity(uniqueId!, 2);
    expect(qty()).toBe(1);
  });

  it('keeps the edited line when its new quantity is refused', async () => {
    stock(2);
    await add();
    const { uniqueId } = usePOSStore.getState().activeOrders[0];
    expect(await add(3, uniqueId)).toBe(false);
    expect(qty()).toBe(1);
    expect(await add(2, uniqueId)).toBe(true);
    expect(qty()).toBe(2);
  });

  it('adds what is left on top of a saved order', async () => {
    stock(1);
    usePOSStore.setState({ isUpdatingOrder: true, orderId: 'INV-1' });
    usePOSStore.getState().loadOrderItems([row]);
    const { uniqueId } = usePOSStore.getState().activeOrders[0];
    await usePOSStore.getState().updateQuantity(uniqueId!, 3);
    await usePOSStore.getState().updateQuantity(uniqueId!, 4);
    expect(qty()).toBe(3);
  });

  it('allows restoring a saved quantity when nothing is left', async () => {
    stock(0);
    usePOSStore.setState({ isUpdatingOrder: true, orderId: 'INV-1' });
    usePOSStore.getState().loadOrderItems([row]);
    const { uniqueId } = usePOSStore.getState().activeOrders[0];
    await usePOSStore.getState().updateQuantity(uniqueId!, 1);
    await usePOSStore.getState().updateQuantity(uniqueId!, 2);
    expect(qty()).toBe(2);
  });

  it('keeps the identity of an edited line when two lines hold the same dish', async () => {
    stock(null);
    usePOSStore.getState().loadOrderItems([
      { ...row, qty: 1, reservation_line_key: 'k1', comment: 'mild' },
      { ...row, qty: 1, name: 'row-2', reservation_line_key: 'k2', comment: 'hot' },
    ]);
    const second = usePOSStore.getState().activeOrders[1];
    await usePOSStore.getState().addToOrder({ ...second, quantity: 3 }, second.uniqueId);
    expect(usePOSStore.getState().activeOrders.map((l) => [l.reservationLineKey, l.quantity]))
      .toEqual([['k1', 1], ['k2', 3]]);
  });

  it('does not limit an unconstrained item or a failed lookup', async () => {
    stock(null);
    await add(5);
    vi.mocked(getItemAvailability).mockRejectedValue(new Error('offline'));
    await add(5);
    expect(qty()).toBe(10);
  });
});
