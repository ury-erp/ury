import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Link, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { formatCurrency } from "@ury/core";
import { showToast } from "@ury/ui";
import OrderPanel from "../components/OrderPanel";
import Orders from "./Orders";
import { useRootStore } from "../store/root-store";
import { syncOrder } from "../lib/order-api";
import {
  getPOSInvoices,
  getPOSInvoiceItems,
  getSplitGroup,
  searchPosInvoice,
  type POSInvoice,
  type SplitGroupInvoice,
} from "../lib/invoice-api";

type Bill = POSInvoice & { docstatus?: number };

const h = vi.hoisted(() => ({
  pos: {} as Record<string, unknown>,
  resetOrderState: vi.fn(),
  callGet: vi.fn(),
}));

vi.mock("../store/pos-store", () => ({
  usePOSStore: () => ({ ...h.pos, resetOrderState: h.resetOrderState }),
}));

vi.mock("../lib/order-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../lib/order-api")>()),
  syncOrder: vi.fn(),
}));

vi.mock("../lib/invoice-api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../lib/invoice-api")>()),
  getPOSInvoices: vi.fn(),
  getPOSInvoiceItems: vi.fn(),
  getSplitGroup: vi.fn(),
  searchPosInvoice: vi.fn(),
}));

vi.mock("@ury/core", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@ury/core")>()),
  call: { get: h.callGet },
}));

vi.mock("@ury/ui", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@ury/ui")>()),
  showToast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() },
}));

vi.mock("../lib/kot-status-api", () => ({ getOrderKotStatus: vi.fn() }));
vi.mock("../components/CustomerSelect", () => ({ CustomerSelect: () => null }));
vi.mock("../components/OrderTypeSelect", () => ({ default: () => null }));
vi.mock("../components/ProductDialog", () => ({ default: () => null }));
vi.mock("../components/CommentDialog", () => ({ default: () => null }));
vi.mock("../components/PaymentDialog", () => ({ default: () => null }));
vi.mock("../components/BillSplitDialog", () => ({ default: () => null }));
vi.mock("../components/BillMergeDialog", () => ({ default: () => null }));
vi.mock("../components/OrderActionsMenu", () => ({ default: () => null }));

vi.mock("../i18n", () => ({
  t: (key: string, opts?: Record<string, unknown>) =>
    opts ? `${key} ${JSON.stringify(opts)}` : key,
}));

const bill = (over: Partial<Bill> = {}): Bill => ({
  name: "POS-0001",
  invoice_printed: 0,
  grand_total: 500,
  rounded_total: 500,
  restaurant_table: null,
  cashier: "cashier1",
  waiter: "user1",
  net_total: 500,
  posting_time: "12:00:00",
  posting_date: "2026-12-31",
  total_taxes_and_charges: 0,
  customer: "CUST-1",
  status: "Draft",
  mobile_number: "",
  order_type: "Take Away",
  ...over,
});

const line = (item_name: string, amount: number) => ({
  name: `${item_name}-row`,
  item_name,
  qty: 1,
  rate: amount,
  price_list_rate: amount,
  amount,
});

// The sync answers with `saved`; the order log lists `listed` and loads `items` for the selected bill.
function arrange(saved: Bill, items = [line("Latte", 500)]) {
  vi.mocked(syncOrder).mockResolvedValue({ message: saved } as never);
  vi.mocked(getPOSInvoices).mockResolvedValue({ invoices: [saved], hasMore: false });
  vi.mocked(getPOSInvoiceItems).mockResolvedValue({ items, taxes: [] });
}

function renderApp() {
  render(
    <MemoryRouter initialEntries={["/register"]}>
      <Link to="/tables">go tables</Link>
      <Link to="/orders">go orders</Link>
      <Routes>
        <Route path="/register" element={<OrderPanel />} />
        <Route path="/orders" element={<Orders />} />
        <Route path="/tables" element={<div>tables stub</div>} />
      </Routes>
    </MemoryRouter>,
  );
}

const send = () => fireEvent.click(screen.getByRole("button", { name: "cart.add_new_order" }));

// The order log is open on `name` and has asked for its list.
async function expectOpened(name: string) {
  expect(await screen.findByRole("heading", { level: 2, name })).toBeInTheDocument();
  await waitFor(() => expect(getPOSInvoices).toHaveBeenCalled());
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(getSplitGroup).mockResolvedValue({ invoices: [], current: "", group: null });
  h.pos = {
    activeOrders: [{ uniqueId: "u1", id: "CART-ITEM", item: "CART-ITEM", name: "Cart Coffee", price: 50, quantity: 1 }],
    selectedOrderType: "Take Away",
    selectedCustomer: { id: "CUST-1", name: "CUST-1" },
    selectedTable: null,
    selectedRoom: null,
    selectedAggregator: null,
    posProfile: { name: "POS-001", cashier: "cashier1", owner: "owner1" },
    paymentModes: ["Cash"],
    noOfPax: 1,
    orderComment: "",
    setOrderComment: vi.fn(),
    setNoOfPax: vi.fn(),
    setSelectedItem: vi.fn(),
    removeFromOrder: vi.fn(),
    updateQuantity: vi.fn(),
    clearOrder: vi.fn(),
    savedQtyByItem: {},
    isUpdatingOrder: false,
    originalOrderType: null,
    orderId: null,
    lastModifiedTime: null,
    orderLoading: false,
    isOrderInteractionDisabled: () => false,
  };
  h.callGet.mockResolvedValue({ message: { has_permission: true } });
  useRootStore.setState({
    user: { name: "user1", roles: [] },
    selectedStatus: "Draft",
    orders: [],
    selectedOrder: null,
    selectedOrderItems: [],
    selectedOrderTaxes: [],
    selectedOrderError: null,
    selectedOrderLoading: false,
    error: null,
    orderSearchQuery: "",
    pagination: { currentPage: 1, hasNextPage: false, itemsPerPage: 10 },
  });
});

describe("send from OrderPanel opens the order log", () => {
  it("B1 selects the Draft tab and shows the bill, even when Recently Paid was selected", async () => {
    useRootStore.setState({ selectedStatus: "Recently Paid" });
    arrange(bill({ name: "POS-B1" }));
    renderApp();
    send();

    await expectOpened("POS-B1");
    expect(getPOSInvoices).not.toHaveBeenCalledWith(expect.objectContaining({ status: "Recently Paid" }));
    expect(getPOSInvoices).toHaveBeenCalledWith(expect.objectContaining({ status: "Draft" }));
    expect(await screen.findByRole("heading", { level: 3, name: "POS-B1" })).toBeInTheDocument();
    expect(useRootStore.getState().selectedOrder?.name).toBe("POS-B1");
    expect(await screen.findByText("Latte")).toBeInTheDocument();
  });

  it("B2 clears an old order search and loads the list without searching", async () => {
    useRootStore.setState({ orderSearchQuery: "old search" });
    arrange(bill({ name: "POS-B2" }));
    renderApp();
    send();

    await expectOpened("POS-B2");
    expect(useRootStore.getState().orderSearchQuery).toBe("");
    expect(searchPosInvoice).not.toHaveBeenCalled();
  });

  it("B3 requests the first page when another page was open", async () => {
    useRootStore.setState({ pagination: { currentPage: 3, hasNextPage: true, itemsPerPage: 10 } });
    arrange(bill({ name: "POS-B3" }));
    renderApp();
    send();

    await expectOpened("POS-B3");
    expect(getPOSInvoices).toHaveBeenCalledWith(expect.objectContaining({ limit_start: 0 }));
    expect(useRootStore.getState().pagination.currentPage).toBe(1);
  });

  it("B4 replaces the previously selected bill with the sent one", async () => {
    useRootStore.setState({
      selectedOrder: bill({ name: "POS-OLD", rounded_total: 900 }),
      selectedOrderItems: [line("Old Tea", 900)],
    });
    arrange(bill({ name: "POS-NEW", rounded_total: 1234 }), [line("Espresso", 1234)]);
    renderApp();
    send();

    await expectOpened("POS-NEW");
    expect(await screen.findByText("Espresso")).toBeInTheDocument();
    expect(screen.getAllByText(formatCurrency(1234)).length).toBeGreaterThan(0);
    expect(screen.queryByText("Old Tea")).not.toBeInTheDocument();
    expect(screen.queryByText(formatCurrency(900))).not.toBeInTheDocument();
  });

  it("B5 requests Unbilled for a table bill that is not printed", async () => {
    arrange(bill({ name: "POS-B5", restaurant_table: "T1", invoice_printed: 0 }));
    renderApp();
    send();

    await expectOpened("POS-B5");
    expect(getPOSInvoices).toHaveBeenCalledWith(expect.objectContaining({ status: "Unbilled" }));
  });

  it("B6 requests Draft for a printed table bill", async () => {
    useRootStore.setState({ selectedStatus: "Unbilled" });
    arrange(bill({ name: "POS-B6", restaurant_table: "T1", invoice_printed: 1 }));
    renderApp();
    send();

    await expectOpened("POS-B6");
    expect(getPOSInvoices).toHaveBeenCalledWith(expect.objectContaining({ status: "Draft" }));
  });

  it("B7 requests Recently Paid for a submitted, paid bill", async () => {
    arrange(bill({ name: "POS-B7", docstatus: 1, status: "Paid" }));
    renderApp();
    send();

    await expectOpened("POS-B7");
    expect(getPOSInvoices).toHaveBeenCalledWith(expect.objectContaining({ status: "Recently Paid" }));
  });

  it("B8a shows split information for a split bill", async () => {
    const first = bill({ name: "POS-S1", custom_split_group: "SG-1", split_index: 1, split_total: 2 });
    const second = bill({ name: "POS-S2", custom_split_group: "SG-1", split_index: 2, split_total: 2 });
    arrange(first);
    vi.mocked(getSplitGroup).mockResolvedValue({
      invoices: [
        { ...first, is_original: true, docstatus: 0 },
        { ...second, is_original: false, docstatus: 0 },
      ] as SplitGroupInvoice[],
      current: "POS-S1",
      group: "SG-1",
    });
    renderApp();
    send();

    await expectOpened("POS-S1");
    expect(await screen.findByText("bill_split.related_bills")).toBeInTheDocument();
  });

  it("B8b shows the combined total for a merged bill", async () => {
    arrange(bill({ name: "POS-M1", rounded_total: 1000, custom_merged_pos_invoice: "POS-M2", custom_merged_total: 150 }));
    renderApp();
    send();

    await expectOpened("POS-M1");
    expect((await screen.findAllByText("bill_merge.combined_total")).length).toBeGreaterThan(0);
    expect(screen.getAllByText(formatCurrency(1150)).length).toBeGreaterThan(0);
    expect(screen.queryByText(formatCurrency(1000))).not.toBeInTheDocument();
  });

  it("B9 shows the load error for the bill but keeps the success toast and sends once", async () => {
    arrange(bill({ name: "POS-B9" }));
    vi.mocked(getPOSInvoiceItems).mockRejectedValueOnce(new Error("items boom"));
    renderApp();
    send();

    expect(await screen.findByText("orders.failed_to_load_details")).toBeInTheDocument();
    expect(screen.getByText("items boom")).toBeInTheDocument();
    expect(syncOrder).toHaveBeenCalledTimes(1);
    expect(showToast.success).toHaveBeenCalledWith("success.order_created");
    expect(showToast.error).not.toHaveBeenCalled();
  });

  it("B10 shows the list error without crashing", async () => {
    arrange(bill({ name: "POS-B10" }));
    vi.mocked(getPOSInvoices).mockRejectedValue(new Error("Failed to load orders"));
    renderApp();
    send();

    await waitFor(() => expect(screen.getByText("orders.failed_to_load")).toBeInTheDocument());
    await waitFor(() => expect(screen.getByText("Failed to load orders")).toBeInTheDocument());
  });

  it("B11 opens the bill when the send resolves after the user left for /tables", async () => {
    const consoleError = vi.spyOn(console, "error");
    const saved = bill({ name: "POS-B11" });
    arrange(saved);
    let resolveSync!: (value: unknown) => void;
    vi.mocked(syncOrder).mockReturnValueOnce(new Promise((resolve) => (resolveSync = resolve)) as never);
    renderApp();
    send();
    fireEvent.click(screen.getByRole("link", { name: "go tables" }));
    expect(await screen.findByText("tables stub")).toBeInTheDocument();

    await act(async () => resolveSync({ message: saved }));

    await expectOpened("POS-B11");
    expect(useRootStore.getState().selectedOrder?.name).toBe("POS-B11");
    expect(consoleError).not.toHaveBeenCalled();
    consoleError.mockRestore();
  });

  it("B12 reloads the list when the order log was opened while the send was running", async () => {
    useRootStore.setState({ selectedStatus: "Recently Paid" });
    const saved = bill({ name: "POS-B12" });
    arrange(saved);
    vi.mocked(getPOSInvoices).mockImplementation(async ({ status }) => ({
      invoices: status === "Draft" ? [saved] : [bill({ name: "POS-PAID", status: "Paid" })],
      hasMore: false,
    }));
    let resolveSync!: (value: unknown) => void;
    vi.mocked(syncOrder).mockReturnValueOnce(new Promise((resolve) => (resolveSync = resolve)) as never);
    renderApp();
    send();
    fireEvent.click(screen.getByRole("link", { name: "go orders" }));
    expect(await screen.findByRole("heading", { level: 3, name: "POS-PAID" })).toBeInTheDocument();

    await act(async () => resolveSync({ message: saved }));

    await expectOpened("POS-B12");
    expect(await screen.findByRole("heading", { level: 3, name: "POS-B12" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { level: 3, name: "POS-PAID" })).not.toBeInTheDocument();
  });

  it("B13 closes a cancel dialog opened on another bill when the send finishes", async () => {
    const saved = bill({ name: "POS-B13" });
    arrange(saved);
    vi.mocked(getPOSInvoices).mockResolvedValue({ invoices: [bill({ name: "POS-OTHER" })], hasMore: false });
    let resolveSync!: (value: unknown) => void;
    vi.mocked(syncOrder).mockReturnValueOnce(new Promise((resolve) => (resolveSync = resolve)) as never);
    renderApp();
    send();
    fireEvent.click(screen.getByRole("link", { name: "go orders" }));
    fireEvent.click(await screen.findByRole("heading", { level: 3, name: "POS-OTHER" }));
    fireEvent.click(await screen.findByRole("button", { name: "orders.cancel_order" }));
    expect(screen.getByRole("dialog")).toBeInTheDocument();

    await act(async () => resolveSync({ message: saved }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(useRootStore.getState().selectedOrder?.name).toBe("POS-B13");
  });
});
