import { beforeEach, describe, expect, it, vi } from 'vitest';
import { usePOSStore } from './pos-store';
import { getItemAvailability } from '../lib/availability-api';

vi.mock('../lib/availability-api', () => ({ getItemAvailability: vi.fn() }));
vi.mock('@ury/ui', () => ({ showToast: { error: vi.fn() } }));

const row = { item_code: 'BIRYANI', item_name: 'Biryani', qty: 1, rate: 250, name: 'row-1', reservation_line_key: 'k1' } as any;
const lines = () => usePOSStore.getState().activeOrders.map((l) => [l.quantity, l.comment || '']);
// What the dialog sends when an existing line is saved.
const save = (quantity: number, comment?: string, index = 0) => {
  const line = usePOSStore.getState().activeOrders[index];
  return usePOSStore.getState().addToOrder({ ...line, quantity, comment }, line.uniqueId);
};
const load = (comment = '', qty = 1) => usePOSStore.getState().loadOrderItems([{ ...row, qty, comment }]);

describe('a different note on plates added to a sent line', () => {
  beforeEach(() => {
    vi.mocked(getItemAvailability).mockResolvedValue({ available_qty: null } as any);
    usePOSStore.setState({
      activeOrders: [], savedQtyByItem: {}, isUpdatingOrder: true, orderId: 'INV-1',
      posProfile: { branch: 'B', company: 'C' } as any,
    });
  });

  it('puts only the added plates on their own line', async () => {
    load();
    await save(2, 'no nuts');
    expect(lines()).toEqual([[1, ''], [1, 'no nuts']]);
    const [sent, added] = usePOSStore.getState().activeOrders;
    expect(sent.reservationLineKey).toBe('k1');
    expect(added.reservationLineKey).not.toBe('k1');
    expect(added.uniqueId).not.toBe(sent.uniqueId);
    expect(added.invoiceItemName).toBeUndefined();
  });

  it('keeps the sent note when the added plates get another', async () => {
    load('no nuts', 2);
    await save(3, 'extra spicy');
    expect(lines()).toEqual([[2, 'no nuts'], [1, 'extra spicy']]);
  });

  it('splits after the quantity was already raised on the cart', async () => {
    load();
    await save(2, '');
    await save(2, 'no nuts');
    expect(lines()).toEqual([[1, ''], [1, 'no nuts']]);
  });

  it('splits when the note box is used after raising the quantity', async () => {
    load();
    await usePOSStore.getState().updateQuantity(usePOSStore.getState().activeOrders[0].uniqueId!, 2);
    usePOSStore.getState().updateItemComment(usePOSStore.getState().activeOrders[0].uniqueId!, 'no nuts');
    expect(lines()).toEqual([[1, ''], [1, 'no nuts']]);
    expect(usePOSStore.getState().activeOrders[1].unsent).toBe(true);
  });

  it('keeps one line when only the note changes', async () => {
    load('', 2);
    await save(2, '1 is no nuts');
    expect(lines()).toEqual([[2, '1 is no nuts']]);
  });

  it('keeps one line when more plates keep the same note', async () => {
    load('mild');
    await save(3, 'mild');
    expect(lines()).toEqual([[3, 'mild']]);
  });

  it('keeps one line for plates ordered together before sending', async () => {
    usePOSStore.setState({ isUpdatingOrder: false, orderId: null });
    await usePOSStore.getState().addToOrder({ id: 'BIRYANI', item: 'BIRYANI', name: 'Biryani', price: 250, quantity: 1 } as any);
    await save(2, '1 is no nuts');
    expect(lines()).toEqual([[2, '1 is no nuts']]);
  });
});
