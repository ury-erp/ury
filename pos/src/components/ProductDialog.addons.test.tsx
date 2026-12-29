import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import ProductDialog from './ProductDialog';

const { addToOrder, state } = vi.hoisted(() => {
  const addToOrder = vi.fn();
  const item = { id: 'ITEM1', item: 'ITEM1', name: 'Biryani', item_name: 'Biryani', price: 300 };
  return {
    addToOrder,
    state: {
      selectedItem: item,
      addToOrder,
      removeFromOrder: vi.fn(),
      setSelectedItem: vi.fn(),
      getItemQuantityFromCart: () => 1,
      activeOrders: [],
      menuItems: [item, { id: 'RAITA', item: 'RAITA', name: 'Raita', item_name: 'Raita', price: 30 }],
    },
  };
});

vi.mock('../store/pos-store', () => ({ usePOSStore: () => state }));
vi.mock('@ury/core', () => ({
  formatCurrency: (amount: number) => `Rs. ${amount}`,
  db: {
    getDoc: vi.fn(async () => ({ custom_pos_add_on_items: [{ item: 'RAITA' }, { item: 'GONE' }] })),
  },
}));
vi.mock('@ury/ui', () => ({
  ProductConfigurator: (props: {
    addons: Array<{ id: string; name: string }>;
    selectedAddonIds: string[];
    onToggleAddon: (id: string) => void;
    onSubmit: () => void;
  }) => (
    <div>
      {props.addons.map((addon) => (
        <button
          key={addon.id}
          aria-pressed={props.selectedAddonIds.includes(addon.id)}
          onClick={() => props.onToggleAddon(addon.id)}
        >
          {addon.name}
        </button>
      ))}
      <button onClick={props.onSubmit}>submit</button>
    </div>
  ),
}));
vi.mock('../i18n', () => ({ t: (key: string) => key }));

describe('ProductDialog add-ons missing from the menu', () => {
  it('cannot be selected or ordered', async () => {
    render(
      <ProductDialog onClose={vi.fn()} initialAddons={[{ id: 'GONE', name: 'GONE', price: 10 }]} />
    );

    const gone = await screen.findByText('GONE (product_dialog.addon_unavailable)');
    expect(gone).toHaveAttribute('aria-pressed', 'false');
    fireEvent.click(gone);
    expect(gone).toHaveAttribute('aria-pressed', 'false');

    fireEvent.click(screen.getByText('Raita'));
    fireEvent.click(screen.getByText('submit'));
    expect(addToOrder.mock.calls.map(([line]) => line.item)).toEqual(['ITEM1', 'RAITA']);
  });
});
