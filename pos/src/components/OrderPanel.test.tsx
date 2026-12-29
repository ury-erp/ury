import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import OrderPanel from "./OrderPanel";

const h = vi.hoisted(() => ({
  state: {} as { activeOrders: any[]; orderId: string | null; profileFlag: number; mergedInvoice?: string },
  getOrderKotStatus: vi.fn(),
}));

vi.mock("../lib/kot-status-api", () => ({
  getOrderKotStatus: h.getOrderKotStatus,
}));

vi.mock("../store/pos-store", () => ({
  usePOSStore: () => ({
    activeOrders: h.state.activeOrders,
    removeFromOrder: vi.fn(),
    updateQuantity: vi.fn(),
    clearOrder: vi.fn(),
    setSelectedItem: vi.fn(),
    orderLoading: false,
    isOrderInteractionDisabled: () => false,
    isUpdatingOrder: false,
    posProfile: { name: "prof1", cashier: "c1", owner: "o1", custom_disable_cart_kot_status: h.state.profileFlag },
    selectedOrderType: "Dine In",
    selectedTable: "Table-1",
    selectedRoom: "Main",
    selectedCustomer: { name: "cust1" },
    selectedAggregator: null,
    resetOrderState: vi.fn(),
    paymentModes: ["Cash"],
    orderId: h.state.orderId,
    orderComment: "",
    setOrderComment: vi.fn(),
    noOfPax: 2,
    setNoOfPax: vi.fn(),
    lastModifiedTime: null,
    savedInvoice: h.state.mergedInvoice ? { mergedInvoice: h.state.mergedInvoice } : null,
  }),
}));

vi.mock("../store/root-store", () => ({
  useRootStore: () => ({
    user: { name: "user1" },
  }),
}));

vi.mock("../lib/order-api", () => ({
  syncOrder: vi.fn(),
}));

vi.mock("@ury/ui", () => ({
  Button: ({ children, ...props }: any) => <button {...props}>{children}</button>,
  Badge: ({ children, ...props }: any) => <span {...props}>{children}</span>,
  cn: (...c: any[]) => c.filter(Boolean).join(" "),
  Spinner: ({ message }: any) => <div>{message}</div>,
  showToast: { success: vi.fn(), error: vi.fn() },
}));

vi.mock("@ury/core", () => ({
  formatCurrency: () => "amount",
}));

vi.mock("./CustomerSelect", () => ({
  CustomerSelect: () => <div>Customer Select</div>,
}));

vi.mock("./OrderTypeSelect", () => ({
  default: () => <div>Order Type Select</div>,
}));

vi.mock("./ProductDialog", () => ({
  default: () => <div>Product Dialog</div>,
}));

vi.mock("./CommentDialog", () => ({
  default: () => <div>Comment Dialog</div>,
}));

vi.mock("../i18n", () => ({
  t: (key: string) => key,
}));

beforeEach(() => {
  h.state = { activeOrders: [], orderId: null, profileFlag: 0 };
  h.getOrderKotStatus.mockReset();
});

describe("OrderPanel", () => {
  it("renders empty cart when no orders", () => {
    render(<OrderPanel />);
    expect(screen.getByText("cart.empty_title")).toBeInTheDocument();
  });

  it("renders order type select", () => {
    render(<OrderPanel />);
    expect(screen.getByText("Order Type Select")).toBeInTheDocument();
  });

  it("renders customer select", () => {
    render(<OrderPanel />);
    expect(screen.getByText("Customer Select")).toBeInTheDocument();
  });

  it("displays pax counter", () => {
    render(<OrderPanel />);
    expect(screen.getByText("cart.pax")).toBeInTheDocument();
  });

  it("disables line editing and sending for a merged bill", () => {
    h.state = {
      activeOrders: [{ uniqueId: "u1", item: "ITEM-1", name: "Americano", price: 12, quantity: 1 }],
      orderId: null,
      profileFlag: 0,
      mergedInvoice: "INV-2",
    };
    render(<OrderPanel />);
    expect(screen.getByRole("button", { name: "cart.add_new_order" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "cart.clear_cart" })).toBeDisabled();
    expect(screen.getByText("errors.merged_bill_locked")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "cart.new_order" })).toBeEnabled();
  });

  describe("KOT status badge", () => {
    const cartItem = {
      uniqueId: "u1", item: "ITEM-1", name: "Americano", price: 12, quantity: 1,
    };
    const open = (profileFlag: number) => {
      h.state = { activeOrders: [cartItem], orderId: "INV-1", profileFlag };
      h.getOrderKotStatus.mockResolvedValue({ items: { "ITEM-1": "QUEUED" }, kots: [] });
    };

    it("shows the badge by default", async () => {
      open(0);
      render(<OrderPanel />);
      expect(await screen.findByTestId("kot-status-badge")).toHaveTextContent("order.kot_sent");
      expect(h.getOrderKotStatus).toHaveBeenCalledWith("INV-1");
    });

    it("hides the badge and skips the status call when the profile hides it", async () => {
      open(1);
      render(<OrderPanel />);
      await Promise.resolve();
      expect(screen.queryByTestId("kot-status-badge")).not.toBeInTheDocument();
      expect(h.getOrderKotStatus).not.toHaveBeenCalled();
    });
  });
});
