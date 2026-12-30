import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi, beforeEach } from "vitest";
import { showToast } from "@ury/ui";
import Orders from "./Orders";
import { reprintKot } from "../lib/order-api";

// Mock UI components first
vi.mock("@ury/ui", () => ({
  Spinner: () => <div data-testid="spinner">Loading...</div>,
  Button: ({ children, onClick, ...props }: any) => (
    <button onClick={onClick} {...props}>
      {children}
    </button>
  ),
  Badge: ({ children }: any) => (
    <span data-testid="badge">{children}</span>
  ),
  Card: ({ children }: any) => <div data-testid="card">{children}</div>,
  CardContent: ({ children }: any) => <div>{children}</div>,
  Dialog: ({ children, open }: any) => open ? <div data-testid="dialog">{children}</div> : null,
  DialogContent: ({ children }: any) => <div>{children}</div>,
  DialogHeader: ({ children }: any) => <div>{children}</div>,
  DialogTitle: ({ children }: any) => <h2>{children}</h2>,
  DialogDescription: ({ children }: any) => <p>{children}</p>,
  DialogFooter: ({ children }: any) => <div>{children}</div>,
  showToast: {
    success: vi.fn(),
    error: vi.fn(),
  },
  Textarea: ({ value, onChange, ...props }: any) => (
    <textarea value={value} onChange={onChange} {...props} />
  ),
}));

// Create a mock store object with correct pagination structure
const mockRootStoreState = {
  orders: [],
  orderLoading: false,
  error: null,
  selectedStatus: "Unbilled",
  pagination: { currentPage: 1, hasNextPage: false },
  selectedOrder: null,
  selectedOrderItems: [],
  selectedOrderTaxes: [],
  selectedOrderLoading: false,
  selectedOrderError: null,
  fetchOrders: vi.fn(),
  setSelectedStatus: vi.fn(),
  goToNextPage: vi.fn(),
  goToPreviousPage: vi.fn(),
  selectOrder: vi.fn(),
  clearSelectedOrder: vi.fn(),
  orderSearchQuery: "",
};

vi.mock("../store/root-store", () => ({
  useRootStore: vi.fn(() => mockRootStoreState),
}));

const mockPosStore: {
  posProfile: {
    name: string;
    enable_payment_without_printing?: number;
    enable_kot_reprint?: number;
  } | null;
  resetOrderState: ReturnType<typeof vi.fn>;
  setSelectedOrderType: ReturnType<typeof vi.fn>;
  setOrderForUpdate: ReturnType<typeof vi.fn>;
  setSelectedTable: ReturnType<typeof vi.fn>;
  setSelectedCustomer: ReturnType<typeof vi.fn>;
  setNoOfPax: ReturnType<typeof vi.fn>;
  setOrderComment: ReturnType<typeof vi.fn>;
  loadOrderItems: ReturnType<typeof vi.fn>;
} = {
  posProfile: { name: "POS-001" },
  resetOrderState: vi.fn(),
  setSelectedOrderType: vi.fn(),
  setOrderForUpdate: vi.fn(),
  setSelectedTable: vi.fn(),
  setSelectedCustomer: vi.fn(),
  setNoOfPax: vi.fn(),
  setOrderComment: vi.fn(),
  loadOrderItems: vi.fn(),
};

vi.mock("../store/pos-store", () => ({
  usePOSStore: () => mockPosStore,
}));

// Mock react-router
const navigateMock = vi.fn();
vi.mock("react-router-dom", () => ({
  useNavigate: () => navigateMock,
}));

// Mock core functions
vi.mock("@ury/core", () => ({
  formatCurrency: (amount: number) => `Rs. ${amount}`,
  normalizeFrappeTime: (time: any) => time || "2026-11-03 12:00:00",
  call: {
    get: vi.fn().mockResolvedValue({ message: { has_permission: true } }),
  },
}));

// Mock order API
vi.mock("../lib/order-api", () => ({
  splitBill: vi.fn().mockResolvedValue(undefined),
  cancelOrder: vi.fn().mockResolvedValue(undefined),
  reprintKot: vi.fn().mockResolvedValue(undefined),
}));

// Mock invoice API
vi.mock("../lib/invoice-api", () => ({
  getOrdersTabForInvoice: vi.fn(),
  getSplitGroup: vi.fn(),
  getCombinedOrderTotals: vi.fn(() => ({
    grandTotal: 1000,
    roundedTotal: 1000,
  })),
  isMergedBill: vi.fn(() => false),
  resolvePrintFormat: vi.fn(() => "Thermal"),
  mapSplitGroupInvoiceToPOSInvoice: vi.fn(),
}));

// Mock print
vi.mock("../lib/print", () => ({
  printOrder: vi.fn().mockResolvedValue(undefined),
}));

// Mock table utils
vi.mock("../lib/table-utils", () => ({
  formatMergedTableLabel: vi.fn((table) => table),
}));

// Mock i18n with proper number formatting support
vi.mock("../i18n", () => ({
  t: (key: string, opts?: any) => {
    if (key === 'orders.pagination.page' && opts?.number) {
      return `Page ${opts.number}`;
    }
    return key;
  },
}));

// Mock components
vi.mock("../components/OrderStatusSidebar", () => ({
  default: () => <div data-testid="order-status-sidebar" />,
}));

vi.mock("../components/PaymentDialog", () => ({
  default: () => <div data-testid="payment-dialog" />,
}));

vi.mock("../components/BillSplitDialog", () => ({
  default: () => <div data-testid="split-dialog" />,
}));

vi.mock("../components/BillMergeDialog", () => ({
  default: () => <div data-testid="merge-dialog" />,
}));

vi.mock("../components/OrderActionsMenu", () => ({
  default: (props: any) => (
    <div data-testid="actions-menu">
      {props.showReprintKOT && (
        <button type="button" onClick={props.onReprintKOT}>
          reprint-kot
        </button>
      )}
    </div>
  ),
}));

vi.mock("../components/SplitGroupPanel", () => ({
  default: () => <div data-testid="split-group-panel" />,
}));

vi.mock("../components/MergedBillPanel", () => ({
  default: () => <div data-testid="merged-bill-panel" />,
}));

describe("Orders Page", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockRootStoreState.fetchOrders.mockClear();
  });

  it("renders the orders page", () => {
    render(<Orders />);

    expect(screen.getByTestId("order-status-sidebar")).toBeInTheDocument();
  });

  it("fetches orders on mount", async () => {
    render(<Orders />);

    await waitFor(() => {
      expect(mockRootStoreState.fetchOrders).toHaveBeenCalled();
    });
  });

  it("shows loading spinner when orders are loading", () => {
    mockRootStoreState.orderLoading = true;

    render(<Orders />);

    expect(screen.getByTestId("spinner")).toBeInTheDocument();

    mockRootStoreState.orderLoading = false;
  });

  it("renders with empty orders list initially", async () => {
    mockRootStoreState.orders = [];

    render(<Orders />);

    await waitFor(() => {
      expect(mockRootStoreState.fetchOrders).toHaveBeenCalled();
    });
  });

  it("has OrderStatusSidebar component", () => {
    render(<Orders />);

    expect(screen.getByTestId("order-status-sidebar")).toBeInTheDocument();
  });

  it("displays no order message when no order is selected", () => {
    mockRootStoreState.selectedOrder = null;
    render(<Orders />);

    expect(screen.getByText(/order.select_to_view/i)).toBeInTheDocument();
  });

  it("displays pagination controls", () => {
    mockRootStoreState.orders = [];
    render(<Orders />);

    expect(screen.getByText(/orders.pagination.previous/i)).toBeInTheDocument();
    expect(screen.getByText(/orders.pagination.next/i)).toBeInTheDocument();
  });

  it("shows please_print_first error when invoice is not printed and enable_payment_without_printing is not enabled", () => {
    mockPosStore.posProfile = { name: "POS-001", enable_payment_without_printing: 0 };
    mockRootStoreState.selectedOrder = {
      name: "ACC-PSINV-0001",
      status: "Unbilled",
      invoice_printed: 0,
      rounded_total: 100,
    } as any;

    render(<Orders />);

    const paymentBtn = screen.getByRole("button", { name: "order.payment" });
    fireEvent.click(paymentBtn);

    expect(showToast.error).toHaveBeenCalledWith("errors.please_print_first");
    expect(screen.queryByTestId("payment-dialog")).not.toBeInTheDocument();
  });

  it("opens payment dialog when invoice is not printed but enable_payment_without_printing is enabled", () => {
    mockPosStore.posProfile = { name: "POS-001", enable_payment_without_printing: 1 };
    mockRootStoreState.selectedOrder = {
      name: "ACC-PSINV-0001",
      status: "Unbilled",
      invoice_printed: 0,
      rounded_total: 100,
    } as any;

    render(<Orders />);

    const paymentBtn = screen.getByRole("button", { name: "order.payment" });
    fireEvent.click(paymentBtn);

    expect(showToast.error).not.toHaveBeenCalled();
    expect(screen.getByTestId("payment-dialog")).toBeInTheDocument();
  });

  describe("KOT reprint", () => {
    const unbilledOrder = {
      name: "ACC-PSINV-0001",
      status: "Unbilled",
      invoice_printed: 0,
      rounded_total: 100,
    } as any;

    it("offers Reprint KOT when the server reports reprint printers", async () => {
      mockPosStore.posProfile = { name: "POS-001", enable_kot_reprint: 1 };
      mockRootStoreState.selectedOrder = unbilledOrder;

      render(<Orders />);
      fireEvent.click(screen.getByRole("button", { name: "reprint-kot" }));

      await waitFor(() => {
        expect(reprintKot).toHaveBeenCalledWith("ACC-PSINV-0001");
        expect(showToast.success).toHaveBeenCalledWith("success.kot_reprinted");
      });
    });

    it("hides Reprint KOT when no printer is opted in", () => {
      mockPosStore.posProfile = { name: "POS-001", enable_kot_reprint: 0 };
      mockRootStoreState.selectedOrder = unbilledOrder;

      render(<Orders />);

      expect(screen.queryByRole("button", { name: "reprint-kot" })).not.toBeInTheDocument();
    });

    it("shows the server's reason when the reprint fails", async () => {
      vi.mocked(reprintKot).mockRejectedValueOnce(new Error("No KOT reprint printers configured"));
      mockPosStore.posProfile = { name: "POS-001", enable_kot_reprint: 1 };
      mockRootStoreState.selectedOrder = unbilledOrder;

      render(<Orders />);
      fireEvent.click(screen.getByRole("button", { name: "reprint-kot" }));

      await waitFor(() => {
        expect(showToast.error).toHaveBeenCalledWith("No KOT reprint printers configured");
      });
      expect(showToast.success).not.toHaveBeenCalled();
    });
  });

  describe("Edit order", () => {
    it("loads the saved invoice rows into the POS cart and opens the register", async () => {
      const rows = [
        {
          name: "row-a",
          item_code: "LATTE",
          item_name: "Latte",
          description: "",
          item_group: "Beverages",
          image: "",
          qty: 2,
          comment: "hot",
          reservation_line_key: "LATTE|||15||0",
          rate: 15,
          amount: 30,
          discount_percentage: 0,
          discount_amount: 0,
        },
        {
          name: "row-b",
          item_code: "LATTE",
          item_name: "Latte",
          description: "",
          item_group: "Beverages",
          image: "",
          qty: 1,
          comment: "",
          reservation_line_key: "LATTE|||15||1",
          rate: 15,
          amount: 15,
          discount_percentage: 0,
          discount_amount: 0,
        },
      ];
      mockRootStoreState.selectedOrder = {
        name: "ACC-PSINV-0002",
        status: "Unbilled",
        invoice_printed: 0,
        rounded_total: 45,
      } as any;

      const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce({
        ok: true,
        json: async () => ({
          message: {
            name: "ACC-PSINV-0002",
            modified: "2026-12-28 10:00:00.000001",
            order_type: "Dine In",
            customer: "CUST-1",
            customer_name: "Walk-in",
            mobile_number: "",
            restaurant_table: null,
            // no_of_pax is a Data field, so the server sends text
            no_of_pax: "4",
            custom_comments: "Birthday",
            items: rows,
          },
        }),
      } as unknown as Response);

      try {
        render(<Orders />);
        fireEvent.click(screen.getByRole("button", { name: "orders.edit_order" }));

        await waitFor(() => {
          expect(navigateMock).toHaveBeenCalledWith("/register");
        });
        expect(mockPosStore.loadOrderItems).toHaveBeenCalledWith(rows);
        expect(mockPosStore.setOrderForUpdate).toHaveBeenCalledWith(
          "ACC-PSINV-0002",
          "2026-12-28 10:00:00.000001"
        );
        expect(mockPosStore.setNoOfPax).toHaveBeenCalledWith(4);
        expect(mockPosStore.setOrderComment).toHaveBeenCalledWith("Birthday");
        expect(fetchSpy).toHaveBeenCalledWith(
          expect.stringContaining("name=ACC-PSINV-0002")
        );
      } finally {
        fetchSpy.mockRestore();
        mockRootStoreState.selectedOrder = null;
      }
    });
  });
});
