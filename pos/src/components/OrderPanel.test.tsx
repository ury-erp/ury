import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import OrderPanel from "./OrderPanel";

const h = vi.hoisted(() => ({
  state: {} as {
    activeOrders: any[];
    orderId: string | null;
    profileFlag: number;
    orderType: string;
    table: string | null;
    customer: { name: string } | null;
    aggregator: { customer: string } | null;
    isUpdatingOrder: boolean;
    originalOrderType: string | null;
  },
  getOrderKotStatus: vi.fn(),
  syncOrder: vi.fn(),
  navigate: vi.fn(),
  resetOrderState: vi.fn(),
  selectOrder: vi.fn(),
  setSelectedStatus: vi.fn(),
  setOrderSearchQuery: vi.fn(),
  toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() },
}));

type State = typeof h.state;

vi.mock("react-router-dom", () => ({
  useNavigate: () => h.navigate,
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
    savedQtyByItem: {},
    orderLoading: false,
    isOrderInteractionDisabled: () => false,
    isUpdatingOrder: h.state.isUpdatingOrder,
    originalOrderType: h.state.originalOrderType,
    posProfile: { name: "prof1", cashier: "c1", owner: "o1", custom_disable_cart_kot_status: h.state.profileFlag },
    selectedOrderType: h.state.orderType,
    selectedTable: h.state.table,
    selectedRoom: "Main",
    selectedCustomer: h.state.customer,
    selectedAggregator: h.state.aggregator,
    resetOrderState: h.resetOrderState,
    paymentModes: ["Cash"],
    orderId: h.state.orderId,
    orderComment: "",
    setOrderComment: vi.fn(),
    noOfPax: 2,
    setNoOfPax: vi.fn(),
    lastModifiedTime: null,
  }),
}));

vi.mock("../store/root-store", () => ({
  useRootStore: Object.assign((selector: (s: { user: unknown }) => unknown) => selector({ user: { name: "user1" } }), {
    getState: () => ({ setOrderSearchQuery: h.setOrderSearchQuery, setSelectedStatus: h.setSelectedStatus, selectOrder: h.selectOrder }),
  }),
}));

vi.mock("../lib/order-api", () => ({
  syncOrder: h.syncOrder,
}));

vi.mock("@ury/ui", () => ({
  Button: ({ children, ...props }: any) => <button {...props}>{children}</button>,
  Badge: ({ children, ...props }: any) => <span {...props}>{children}</span>,
  cn: (...c: any[]) => c.filter(Boolean).join(" "),
  Spinner: ({ message }: any) => <div>{message}</div>,
  showToast: h.toast,
}));

vi.mock("@ury/core", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@ury/core")>()),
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

const cartItem = { uniqueId: "u1", item: "ITEM-1", name: "Americano", price: 12, quantity: 1 };

const defaults = (): State => ({
  activeOrders: [],
  orderId: null,
  profileFlag: 0,
  orderType: "Dine In",
  table: "Table-1",
  customer: { name: "cust1" },
  aggregator: null,
  isUpdatingOrder: false,
  originalOrderType: null,
});

// The invoice sync_order returns for a saved order.
const invoice = (order_type: string) => ({
  name: "INV-1",
  docstatus: 0,
  status: "Draft",
  invoice_printed: 0,
  restaurant_table: null,
  order_type,
});

const renderWith = (state: Partial<State>) => {
  h.state = { ...defaults(), activeOrders: [cartItem], ...state };
  render(<OrderPanel />);
};

const clickSend = () => fireEvent.click(screen.getByRole("button", { name: /cart\.(add_new_order|update_order)/ }));

// Renders the panel with `state`, answers the sync with `answer` (an Error rejects) and clicks send.
const sendOrder = (state: Partial<State>, answer?: unknown) => {
  if (answer instanceof Error) h.syncOrder.mockRejectedValue(answer);
  else h.syncOrder.mockResolvedValue(answer ?? { message: invoice(state.orderType ?? "Dine In") });
  renderWith(state);
  clickSend();
};

beforeEach(() => {
  vi.resetAllMocks();
  h.state = defaults();
  h.getOrderKotStatus.mockResolvedValue({ items: {}, kots: [] });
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

  describe("KOT status badge", () => {
    const open = (profileFlag: number) => {
      h.state = { ...h.state, activeOrders: [cartItem], orderId: "INV-1", profileFlag };
      h.getOrderKotStatus.mockResolvedValue({ items: { "ITEM-1": "QUEUED" }, kots: [] });
    };

    it("shows the badge by default", async () => {
      open(0);
      render(<OrderPanel />);
      expect(await screen.findByTestId("kot-status-badge")).toHaveTextContent("order.kot_sent");
      expect(h.getOrderKotStatus).toHaveBeenCalledWith("INV-1");
    });

    it("shows each line's note, and no badge on a line not yet sent", async () => {
      open(0);
      h.state.activeOrders = [cartItem, { ...cartItem, uniqueId: "u2", comment: "no nuts", unsent: true }];
      render(<OrderPanel />);
      expect(await screen.findAllByTestId("kot-status-badge")).toHaveLength(1);
      expect(screen.getByText("no nuts")).toBeInTheDocument();
    });

    it("hides the badge and skips the status call when the profile hides it", async () => {
      open(1);
      render(<OrderPanel />);
      await Promise.resolve();
      expect(screen.queryByTestId("kot-status-badge")).not.toBeInTheDocument();
      expect(h.getOrderKotStatus).not.toHaveBeenCalled();
    });
  });

  describe("after a send", () => {
    const NON_DINE_IN: [string, Partial<State>][] = [
      ["Take Away", { table: null }],
      ["Delivery", { table: null }],
      ["Phone In", { table: null }],
      ["Aggregators", { table: null, customer: null, aggregator: { customer: "AGG-1" } }],
    ];

    it.each(NON_DINE_IN)("A1: new %s order opens its bill in the order log and resets the cart", async (orderType, extra) => {
      sendOrder({ orderType, ...extra });
      await waitFor(() => expect(h.navigate).toHaveBeenCalledTimes(1));
      expect(h.syncOrder.mock.calls[0][0]).toMatchObject({ invoice: null, order_type: orderType });
      expect(h.selectOrder).toHaveBeenCalledWith(invoice(orderType));
      expect(h.setSelectedStatus).toHaveBeenCalledWith("Draft");
      expect(h.setOrderSearchQuery).toHaveBeenCalledWith("");
      expect(h.navigate).toHaveBeenCalledWith("/orders");
      expect(h.resetOrderState).toHaveBeenCalledTimes(1);
    });

    it("A2: updating an existing Take Away bill sends its invoice and opens that same bill", async () => {
      sendOrder({ orderType: "Take Away", table: null, isUpdatingOrder: true, orderId: "INV-1", originalOrderType: "Take Away" });
      await waitFor(() => expect(h.navigate).toHaveBeenCalledWith("/orders"));
      expect(h.syncOrder.mock.calls[0][0]).toMatchObject({ invoice: "INV-1" });
      expect(h.selectOrder).toHaveBeenCalledWith(invoice("Take Away"));
    });

    it.each([
      ["new", {}],
      ["update", { isUpdatingOrder: true, orderId: "INV-1", originalOrderType: "Dine In" }],
    ])("A3: %s Dine In order is sent and the cart reset, without opening the order log", async (_, extra) => {
      sendOrder({ orderType: "Dine In", ...extra });
      await waitFor(() => expect(h.resetOrderState).toHaveBeenCalledTimes(1));
      expect(h.navigate).not.toHaveBeenCalled();
      expect(h.setSelectedStatus).not.toHaveBeenCalled();
      expect(h.selectOrder).not.toHaveBeenCalled();
    });

    it("A4: editing a Dine In bill into Take Away sends no table and opens the bill", async () => {
      sendOrder({ orderType: "Take Away", originalOrderType: "Dine In", table: "Table-1", isUpdatingOrder: true, orderId: "INV-1" });
      await waitFor(() => expect(h.navigate).toHaveBeenCalledWith("/orders"));
      expect(h.syncOrder.mock.calls[0][0].table).toBeUndefined();
      expect(h.selectOrder).toHaveBeenCalledWith(invoice("Take Away"));
    });

    it("A5: editing a Take Away bill into Dine In with a table does not open the order log", async () => {
      sendOrder({ orderType: "Dine In", originalOrderType: "Take Away", table: "Table-1", isUpdatingOrder: true, orderId: "INV-1" });
      await waitFor(() => expect(h.resetOrderState).toHaveBeenCalledTimes(1));
      expect(h.syncOrder.mock.calls[0][0].table).toBe("Table-1");
      expect(h.navigate).not.toHaveBeenCalled();
      expect(h.selectOrder).not.toHaveBeenCalled();
    });

    it("A6: a Failure answer shows an error and keeps the cart and the order log closed", async () => {
      sendOrder({ orderType: "Take Away" }, { message: { status: "Failure" } });
      await waitFor(() => expect(h.toast.error).toHaveBeenCalledTimes(1));
      expect(h.navigate).not.toHaveBeenCalled();
      expect(h.selectOrder).not.toHaveBeenCalled();
      expect(h.resetOrderState).not.toHaveBeenCalled();
    });

    it("A7: a rejected sync shows an error and keeps the cart and the order log closed", async () => {
      sendOrder({ orderType: "Take Away" }, new Error("network down"));
      await waitFor(() => expect(h.toast.error).toHaveBeenCalledTimes(1));
      expect(h.navigate).not.toHaveBeenCalled();
      expect(h.selectOrder).not.toHaveBeenCalled();
      expect(h.resetOrderState).not.toHaveBeenCalled();
    });

    it.each([
      ["missing customer", { orderType: "Take Away", customer: null }],
      ["missing aggregator", { orderType: "Aggregators", customer: null, aggregator: null }],
    ])("A8: %s blocks the send without opening the order log", async (_, state) => {
      sendOrder(state as Partial<State>);
      await waitFor(() => expect(h.toast.error).toHaveBeenCalledTimes(1));
      expect(h.syncOrder).not.toHaveBeenCalled();
      expect(h.navigate).not.toHaveBeenCalled();
    });

    it("A9: two fast clicks on send sync once and open the order log once", async () => {
      let answer!: (value: unknown) => void;
      h.syncOrder.mockReturnValue(new Promise((resolve) => (answer = resolve)));
      renderWith({ orderType: "Take Away" });
      const button = screen.getByRole("button", { name: "cart.add_new_order" });
      // One act block so the second click lands before React re-renders the button as disabled.
      act(() => {
        fireEvent.click(button);
        fireEvent.click(button);
      });
      answer({ message: invoice("Take Away") });
      await waitFor(() => expect(h.navigate).toHaveBeenCalledTimes(1));
      expect(h.syncOrder).toHaveBeenCalledTimes(1);
    });

    it("A10: a dish not sent to the kitchen shows a warning and still opens the order log", async () => {
      sendOrder({ orderType: "Take Away" }, { message: { ...invoice("Take Away"), items_not_sent_to_kitchen: ["Paneer"] } });
      await waitFor(() => expect(h.navigate).toHaveBeenCalledWith("/orders"));
      expect(h.toast.warning).toHaveBeenCalledTimes(1);
      expect(h.selectOrder).toHaveBeenCalledWith(expect.objectContaining({ items_not_sent_to_kitchen: ["Paneer"] }));
    });
  });
});
