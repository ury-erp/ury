import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterAll, describe, expect, it, vi, beforeEach } from "vitest";
import { showToast } from "@ury/ui";
import { getOpenBillRiders } from "../lib/register-api";
import Orders from "./Orders";
import { fetchInvoiceByName, reprintKot } from "../lib/order-api";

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
  Card: ({ children, onClick }: any) => <div data-testid="card" onClick={onClick}>{children}</div>,
  Select: ({ children, value, onValueChange, placeholder: _p, ...props }: any) => (
    <select value={value} onChange={(e) => onValueChange(e.target.value)} {...props}>{children}</select>
  ),
  SelectItem: ({ children, value }: any) => <option value={value}>{children}</option>,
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
  statusChosen: false,
  user: null as { name: string; roles: string[] } | null,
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
  loadOrderItems: ReturnType<typeof vi.fn>;
  loadSavedInvoice: ReturnType<typeof vi.fn>;
  cancelTableLoad: ReturnType<typeof vi.fn>;
} = {
  posProfile: { name: "POS-001" },
  resetOrderState: vi.fn(),
  setSelectedOrderType: vi.fn(),
  setOrderForUpdate: vi.fn(),
  setSelectedTable: vi.fn(),
  setSelectedCustomer: vi.fn(),
  loadOrderItems: vi.fn(),
  loadSavedInvoice: vi.fn(),
  cancelTableLoad: vi.fn(),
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
  canTableTransfer: vi.fn(() => false),
  canCaptainTransfer: vi.fn(() => false),
  call: {
    get: vi.fn().mockResolvedValue({ message: { has_permission: true } }),
  },
}));

// Mock order API
vi.mock("../lib/order-api", () => ({
  splitBill: vi.fn().mockResolvedValue(undefined),
  cancelOrder: vi.fn().mockResolvedValue(undefined),
  reprintKot: vi.fn().mockResolvedValue(undefined),
  fetchInvoiceByName: vi.fn(),
}));

// Mock invoice API
vi.mock("../lib/invoice-api", () => ({
  getOrdersTabForInvoice: vi.fn(),
  getOpenBillsForTable: vi.fn(),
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
  default: (props: any) => (
    <div data-testid="order-status-sidebar" data-outstanding={String(!!props.showOutstanding)} />
  ),
}));

vi.mock("../components/BillRequestStrip", () => ({
  default: () => <div data-testid="bill-requests" />,
}));

vi.mock("../lib/register-api", () => ({
  getOpenBillRiders: vi.fn().mockResolvedValue([]),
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

  it("opens the payment dialog for an unprinted bill on a print-required profile", () => {
    mockPosStore.posProfile = { name: "POS-001", enable_payment_without_printing: 0 };
    mockRootStoreState.selectedOrder = {
      name: "ACC-PSINV-0001",
      status: "Unbilled",
      invoice_printed: 0,
      rounded_total: 100,
    } as any;

    render(<Orders />);
    fireEvent.click(screen.getByRole("button", { name: "orders.settle_bill" }));

    expect(showToast.error).not.toHaveBeenCalled();
    expect(screen.getByTestId("payment-dialog")).toBeInTheDocument();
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

    const paymentBtn = screen.getByRole("button", { name: "orders.settle_bill" });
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

      const doc = {
        name: "ACC-PSINV-0002",
        order_type: "Dine In",
        customer: "CUST-1",
        customer_name: "Walk-in",
        mobile_number: "",
        restaurant_table: null,
        items: rows,
      };
      vi.mocked(fetchInvoiceByName).mockResolvedValueOnce(doc as any);

      try {
        render(<Orders />);
        fireEvent.click(screen.getByRole("button", { name: "orders.edit_order" }));

        await waitFor(() => {
          expect(navigateMock).toHaveBeenCalledWith("/register");
        });
        expect(fetchInvoiceByName).toHaveBeenCalledWith("ACC-PSINV-0002");
        expect(mockPosStore.loadSavedInvoice).toHaveBeenCalledWith(doc);
      } finally {
        mockRootStoreState.selectedOrder = null;
      }
    });
  });

  describe("Edit order during a table load", () => {
    it("cancels the table load before loading the bill", async () => {
      mockRootStoreState.selectedOrder = { name: "B", status: "Unbilled", invoice_printed: 0 } as any;
      vi.mocked(fetchInvoiceByName).mockResolvedValueOnce({ name: "B", items: [] } as any);
      mockPosStore.cancelTableLoad.mockClear();
      mockPosStore.loadSavedInvoice.mockClear();
      try {
        render(<Orders />);
        fireEvent.click(screen.getByRole("button", { name: "orders.edit_order" }));
        await waitFor(() => expect(mockPosStore.loadSavedInvoice).toHaveBeenCalled());
        expect(mockPosStore.cancelTableLoad.mock.invocationCallOrder[0])
          .toBeLessThan(mockPosStore.loadSavedInvoice.mock.invocationCallOrder[0]);
      } finally {
        mockRootStoreState.selectedOrder = null;
      }
    });
  });

  describe("Outstanding", () => {
    const row = (name: string, over: Record<string, unknown> = {}) => ({
      name,
      status: "Draft",
      invoice_printed: 0,
      rounded_total: 100,
      order_type: "Delivery",
      customer: "CUST",
      posting_date: "2026-12-30",
      posting_time: "12:00:00",
      restaurant_table: null,
      waiter: "Wendy",
      age_minutes: 75,
      items_preview: [{ item_name: "Latte", qty: 2 }],
      ...over,
    });

    const reset = () => {
      mockPosStore.posProfile = { name: "POS-001", branch: "Main" } as any;
      mockRootStoreState.user = { name: "cash@x.test", roles: [] };
      mockRootStoreState.statusChosen = true;
      mockRootStoreState.selectedStatus = "Outstanding";
      mockRootStoreState.selectedOrder = null;
    };
    beforeEach(reset);
    afterAll(() => {
      mockRootStoreState.user = null;
      mockRootStoreState.statusChosen = false;
      mockRootStoreState.selectedStatus = "Unbilled";
      mockRootStoreState.orders = [] as any;
    });

    it("is the default tab for a user who can bill", () => {
      mockRootStoreState.statusChosen = false;
      mockRootStoreState.selectedStatus = "Draft";
      render(<Orders />);

      expect(mockRootStoreState.setSelectedStatus).toHaveBeenCalledWith("Outstanding");
      expect(screen.getByTestId("order-status-sidebar")).toHaveAttribute("data-outstanding", "true");
      expect(screen.getByTestId("bill-requests")).toBeInTheDocument();
    });

    it("is not offered to a user who cannot bill", () => {
      mockPosStore.posProfile = { name: "POS-001", branch: "Main", role_allowed_for_billing: [{ role: "Cashier" }] } as any;
      mockRootStoreState.statusChosen = false;
      render(<Orders />);

      expect(mockRootStoreState.setSelectedStatus).not.toHaveBeenCalled();
      expect(mockRootStoreState.fetchOrders).toHaveBeenCalled();
      expect(screen.getByTestId("order-status-sidebar")).toHaveAttribute("data-outstanding", "false");
      expect(screen.queryByTestId("bill-requests")).not.toBeInTheDocument();
    });

    it("shows waiter, items, age and print state on each row", () => {
      mockRootStoreState.orders = [
        row("INV-1"),
        row("INV-2", { invoice_printed: 1 }),
        row("INV-3", { invoice_printed: 1, custom_bill_changed_after_print: 1 }),
      ] as any;
      render(<Orders />);

      expect(screen.getAllByText("2× Latte")).toHaveLength(3);
      expect(screen.getAllByText("Wendy")).toHaveLength(3);
      expect(screen.getAllByText("orders.age_hours")).toHaveLength(3);
      expect(screen.getByText("orders.not_printed")).toBeInTheDocument();
      expect(screen.getByText("orders.printed")).toBeInTheDocument();
      expect(screen.getByText("orders.changed_after_print")).toBeInTheDocument();
      expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
    });

    it("asks the server for one rider's bills", async () => {
      vi.mocked(getOpenBillRiders).mockResolvedValue([{ name: "sam@x.test", full_name: "Sam" }]);
      const setRiderFilter = vi.fn();
      Object.assign(mockRootStoreState, { setRiderFilter, orders: [row("INV-2", { custom_delivery_rider: "sam@x.test" })] });
      render(<Orders />);
      await screen.findByRole("option", { name: "Sam" });
      // The bill itself names the rider too.
      expect(screen.getAllByText(/Sam/).length).toBeGreaterThan(1);

      fireEvent.change(screen.getByRole("combobox"), { target: { value: "sam@x.test" } });

      expect(setRiderFilter).toHaveBeenCalledWith("sam@x.test");
      vi.mocked(getOpenBillRiders).mockResolvedValue([]);
    });

    it("labels print, split and settle on the selected bill", () => {
      mockRootStoreState.selectedOrder = row("INV-1") as any;
      mockRootStoreState.selectedOrderItems = [{ name: "r1", item_name: "Latte", qty: 2, rate: 1, amount: 2 }] as any;
      render(<Orders />);

      expect(screen.getByRole("button", { name: "orders.print_bill" })).toHaveClass("min-h-11");
      expect(screen.getByRole("button", { name: "bill_split.split_bill" })).toHaveClass("min-h-11");
      expect(screen.getByRole("button", { name: "orders.settle_bill" })).toHaveClass("min-h-11");
      mockRootStoreState.selectedOrderItems = [];
    });

    it("keeps Recently Paid editable under its old label", () => {
      mockRootStoreState.selectedOrder = row("INV-1", { status: "Recently Paid" }) as any;
      render(<Orders />);

      expect(screen.getByRole("button", { name: "order.payment" })).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "orders.print_receipt" })).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "orders.settle_bill" })).not.toBeInTheDocument();
    });
  });
});
