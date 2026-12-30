import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import ProductDialog from "./ProductDialog";

const store = vi.hoisted(() => ({
  selectedItem: { id: "DISH", name: "Biryani", price: 320, item: "DISH", item_name: "Biryani", course: "Main" },
  activeOrders: [] as unknown[],
  menuItems: [],
  addToOrder: vi.fn(),
  removeFromOrder: vi.fn(),
  setSelectedItem: vi.fn(),
  getItemQuantityFromCart: vi.fn().mockReturnValue(0),
}));

vi.mock("../store/pos-store", () => ({ usePOSStore: () => store }));
vi.mock("../i18n", () => ({ t: (key: string) => key }));
vi.mock("@ury/core", () => ({
  formatCurrency: (amount: number) => `Rs. ${amount}`,
  db: { getDoc: vi.fn().mockResolvedValue({}) },
}));
vi.mock("@ury/ui", () => ({
  ProductConfigurator: ({ quantity, onQuantityChange, onSubmit }: {
    quantity: string;
    onQuantityChange: (value: string) => void;
    onSubmit: () => void;
  }) => (
    <div>
      <input aria-label="quantity" value={quantity} onChange={(e) => onQuantityChange(e.target.value)} />
      <button type="button" onClick={onSubmit}>save</button>
    </div>
  ),
}));

const line = { ...store.selectedItem, quantity: 3, price: 300, comment: "no nuts", uniqueId: "DISH-line", reservationLineKey: "saved-key" };

const saveWith = async (quantity: string) => {
  const input = screen.getByLabelText("quantity");
  await userEvent.clear(input);
  await userEvent.type(input, quantity);
  await userEvent.click(screen.getByText("save"));
};

describe("ProductDialog opened from the menu", () => {
  beforeEach(() => {
    store.addToOrder.mockReset().mockResolvedValue(true);
    store.activeOrders = [line];
  });

  it("shows the current quantity and sets the chosen one on that line", async () => {
    render(<ProductDialog onClose={vi.fn()} />);
    expect(screen.getByLabelText("quantity")).toHaveValue("3");
    await saveWith("5");
    expect(store.addToOrder).toHaveBeenCalledWith(
      expect.objectContaining({ quantity: 5, price: 300, comment: "no nuts", reservationLineKey: "saved-key" }),
      "DISH-line",
    );
  });

  it("adds a new line for a dish that is not in the cart", async () => {
    store.activeOrders = [];
    render(<ProductDialog onClose={vi.fn()} />);
    await saveWith("2");
    expect(store.addToOrder).toHaveBeenCalledWith(expect.objectContaining({ quantity: 2, price: 320 }), undefined);
  });
});
