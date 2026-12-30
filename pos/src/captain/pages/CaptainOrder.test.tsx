import { describe, it, expect, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import CaptainOrder from "./CaptainOrder";
import { syncOrder } from "../../lib/order-api";

const { table, store } = vi.hoisted(() => ({
  table: {} as Record<string, unknown>,
  store: {} as Record<string, unknown>,
}));

vi.mock("../hooks/useTableOrderContext", () => ({
  useTableOrderContext: () => ({
    context: null,
    permissions: null,
    isContextLoading: true,
    contextError: null,
    isOrderReady: false,
    alreadyOrderedLines: [],
    newOrChangedLines: [],
    reductionPendingLines: [],
    ...table,
  }),
}));

vi.mock("../../store/pos-store", () => ({
  usePOSStore: () => ({
    activeOrders: [],
    removeFromOrder: vi.fn(),
    updateQuantity: vi.fn(),
    updateItemComment: vi.fn(),
    setSelectedItem: vi.fn(),
    isUpdatingOrder: false,
    orderId: null,
    posProfile: null,
    paymentModes: [],
    orderComment: "",
    noOfPax: 1,
    setNoOfPax: vi.fn(),
    lastModifiedTime: null,
    selectedRoom: "",
    selectedCustomer: null,
    clearTableOrder: vi.fn(),
    isOrderInteractionDisabled: () => false,
    ...store,
  }),
}));

vi.mock("../../store/root-store", () => ({
  useRootStore: (select: any) => select({ user: { name: "user1" } }),
}));

vi.mock("react-router-dom", () => ({
  useNavigate: () => vi.fn(),
  useParams: () => ({ table: "T1" }),
}));

vi.mock("../../lib/order-api", () => ({
  syncOrder: vi.fn(),
  reprintKot: vi.fn(),
  tableTransfer: vi.fn(),
  captainTransfer: vi.fn(),
}));

vi.mock("../../lib/print", () => ({ printOrder: vi.fn() }));
vi.mock("../../lib/invoice-api", () => ({ resolvePrintFormat: vi.fn(() => "default") }));
vi.mock("../../lib/table-api", () => ({ getVacantTablesForBranch: vi.fn() }));

vi.mock("@ury/ui", () => ({
  Button: ({ children, ...props }: any) => <button {...props}>{children}</button>,
  Spinner: ({ message }: any) => <div>{message}</div>,
  cn: (...args: any[]) => args.filter(Boolean).join(" "),
  showToast: { error: vi.fn(), success: vi.fn() },
}));

vi.mock("@ury/core", () => ({
  formatCurrency: (amount: number) => `Rs. ${amount}`,
  createSendGuard: () => ({ tryAcquire: () => true, release: vi.fn(), settle: vi.fn(), requestIdFor: () => "r1" }),
  isServerAnswer: () => false,
  itemsNotSentToKitchen: () => [],
}));

vi.mock("../components/CaptainMenu", () => ({ default: () => <div>Menu</div> }));
vi.mock("../components/CaptainOrderLine", () => ({ default: () => <div>Line</div> }));
vi.mock("../components/CaptainActionsMenu", () => ({ default: () => <div>Actions</div> }));
vi.mock("../../components/ProductDialog", () => ({ default: () => null }));
vi.mock("../../components/CommentDialog", () => ({ default: () => null }));
vi.mock("../../components/TableTransferDialog", () => ({ default: () => null }));
vi.mock("../../components/CaptainTransferDialog", () => ({ default: () => null }));
vi.mock("../../components/CustomerSelect", () => ({ CustomerSelect: () => null }));

describe("CaptainOrder", () => {
  it("renders loading state", () => {
    render(<CaptainOrder />);
    expect(screen.getByText(/Loading table/)).toBeInTheDocument();
  });

  it("says an order of another counter is not shown", () => {
    Object.assign(table, {
      context: { other_counter: true },
      permissions: { view: false },
      isContextLoading: false,
    });
    render(<CaptainOrder />);
    expect(screen.getByText("This order belongs to another counter.")).toBeInTheDocument();
  });

  it("sends the order on the counter in the store", async () => {
    Object.assign(table, {
      context: null,
      permissions: { view: true, modify: true },
      isContextLoading: false,
      isOrderReady: true,
    });
    Object.assign(store, {
      posProfile: { name: "C2" },
      activeOrders: [{ id: "I1", uniqueId: "I1", name: "Tea", price: 10, quantity: 1 }],
      selectedCustomer: { id: "CUST", name: "CUST" },
    });
    vi.mocked(syncOrder).mockResolvedValue({ message: {} as any });
    render(<CaptainOrder />);

    fireEvent.click(screen.getAllByText("Send Order")[0]);

    await waitFor(() =>
      expect(syncOrder).toHaveBeenCalledWith(expect.objectContaining({ pos_profile: "C2" }))
    );
  });
});
