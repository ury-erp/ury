import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import OrderPanel from "./OrderPanel";

const h = vi.hoisted(() => ({
  syncOrder: vi.fn(),
  resetOrderState: vi.fn(),
  toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() },
}));

vi.mock("../lib/kot-status-api", () => ({ getOrderKotStatus: vi.fn() }));
vi.mock("../lib/order-api", () => ({ syncOrder: h.syncOrder }));
vi.mock("react-router-dom", () => ({ useNavigate: () => vi.fn() }));
vi.mock("../store/root-store", () => ({
  useRootStore: Object.assign((select: (state: unknown) => unknown) => select({ user: { name: "user1" } }), {
    getState: () => ({ setOrderSearchQuery: vi.fn(), setSelectedStatus: vi.fn(), selectOrder: vi.fn() }),
  }),
}));
vi.mock("../store/pos-store", () => ({
  usePOSStore: () => ({
    activeOrders: [{ uniqueId: "u1", item: "PANEER", name: "Paneer", price: 240, quantity: 1 }],
    removeFromOrder: vi.fn(),
    updateQuantity: vi.fn(),
    clearOrder: vi.fn(),
    setSelectedItem: vi.fn(),
    orderLoading: false,
    isOrderInteractionDisabled: () => false,
    isUpdatingOrder: false,
    posProfile: { name: "prof1", cashier: "c1", owner: "o1" },
    selectedOrderType: "Take Away",
    selectedTable: null,
    selectedRoom: null,
    selectedCustomer: { id: "cust1", name: "cust1" },
    selectedAggregator: null,
    resetOrderState: h.resetOrderState,
    paymentModes: ["Cash"],
    orderId: null,
    orderComment: "",
    setOrderComment: vi.fn(),
    noOfPax: 2,
    setNoOfPax: vi.fn(),
    lastModifiedTime: null,
  }),
}));
vi.mock("@ury/ui", async () => ({
  ...(await vi.importActual<typeof import("@ury/ui")>("@ury/ui")),
  showToast: h.toast,
}));
vi.mock("./CustomerSelect", () => ({ CustomerSelect: () => null }));
vi.mock("./OrderTypeSelect", () => ({ default: () => null }));
vi.mock("./ProductDialog", () => ({ default: () => null }));
vi.mock("./CommentDialog", () => ({ default: () => null }));
vi.mock("../i18n", () => ({
  t: (key: string, params?: { items?: string }) => (params?.items ? `${key}: ${params.items}` : key),
}));

const send = async (message: unknown) => {
  h.syncOrder.mockResolvedValue({ message });
  render(<OrderPanel />);
  const buttons = screen.getAllByRole("button");
  fireEvent.click(buttons[buttons.length - 1]);
  await waitFor(() => expect(h.resetOrderState).toHaveBeenCalled());
};

describe("OrderPanel, dishes no kitchen received", () => {
  beforeEach(() => vi.clearAllMocks());

  it("names them in a warning that stays until dismissed, instead of the success message", async () => {
    await send({ name: "INV-1", items_not_sent_to_kitchen: ["Paneer", "Dal"] });

    expect(h.toast.warning).toHaveBeenCalledWith("success.not_sent_to_kitchen: Paneer, Dal", { autoClose: false });
    expect(h.toast.success).not.toHaveBeenCalled();
  });

  it("shows only the success message when every dish was sent", async () => {
    await send({ name: "INV-1", items_not_sent_to_kitchen: [] });

    expect(h.toast.success).toHaveBeenCalledWith("success.order_created");
    expect(h.toast.warning).not.toHaveBeenCalled();
  });
});
