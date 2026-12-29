import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import ProductDialog from './ProductDialog';
import type { OrderItem } from '../store/pos-store';

const h = vi.hoisted(() => ({ cart: [] as unknown[], add: vi.fn(), remove: vi.fn(), error: vi.fn() }));
const item = { id: 'TEA', item: 'TEA', item_name: 'Tea', name: 'Tea', price: 10 };

vi.mock('../store/pos-store', () => ({
  usePOSStore: () => ({
    selectedItem: item,
    addToOrder: h.add,
    removeFromOrder: h.remove,
    setSelectedItem: vi.fn(),
    activeOrders: h.cart,
    menuItems: [],
  }),
}));
vi.mock('@ury/core', () => ({ formatCurrency: String, db: { getDoc: vi.fn(async () => ({})) } }));
vi.mock('@ury/ui', () => ({
  showToast: { error: h.error },
  ProductConfigurator: (props: {
    quantity: string;
    onQuantityChange: (value: string) => void;
    onSubmit: () => void;
    labels: { submit: string };
  }) => (
    <>
      <input aria-label="qty" value={props.quantity} onChange={(e) => props.onQuantityChange(e.target.value)} />
      <button type="button" onClick={props.onSubmit}>{props.labels.submit}</button>
    </>
  ),
}));
vi.mock('../i18n', () => ({ t: (key: string) => key }));

const inCart = { ...item, quantity: 2, uniqueId: 'K' } as unknown as OrderItem;

beforeEach(() => {
  vi.clearAllMocks();
  h.cart = [inCart];
});

describe('ProductDialog quantity', () => {
  it('starts a new entry at one and says it adds, for an item already in the cart', () => {
    render(<ProductDialog onClose={vi.fn()} />);
    expect(screen.getByLabelText('qty')).toHaveValue('1');
    fireEvent.click(screen.getByText('product_dialog.add_to_order'));
    expect(h.add).toHaveBeenCalledWith(expect.objectContaining({ quantity: 1 }));
  });

  it('keeps the edited line when the new quantity is over the limit', () => {
    render(<ProductDialog onClose={vi.fn()} editMode initialQuantity={2} itemToReplace={inCart} />);
    fireEvent.change(screen.getByLabelText('qty'), { target: { value: '100' } });
    fireEvent.click(screen.getByText('product_dialog.update_order'));
    expect(h.remove).not.toHaveBeenCalled();
    expect(h.add).not.toHaveBeenCalled();
    expect(h.error).toHaveBeenCalledWith('errors.max_quantity_reached');
  });
});
