import { describe, expect, it, vi, beforeEach } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import PaymentDialog from "./PaymentDialog";
import { printOrder } from "../lib/print";
import { call } from "@ury/core";
import { showToast } from "@ury/ui";
import { previewBillDiscount } from "../lib/register-api";

const mockUsePOSStore = vi.fn();

vi.mock("../store/pos-store", () => ({
  // getState is read by markBillPrinted after a print.
  usePOSStore: Object.assign(() => mockUsePOSStore(), { getState: () => mockUsePOSStore() }),
}));

// The browser print window is now opened on the click, before any request.
vi.mock("../lib/print", () => ({
  printOrder: vi.fn().mockResolvedValue("qz"),
  openPrintWindow: vi.fn(() => ({ close: vi.fn(), closed: false })),
  PrintBlockedError: class PrintBlockedError extends Error {},
}));

vi.mock("@ury/core", () => ({
  formatCurrency: (amount: number) => `Rs. ${amount.toFixed(2)}`,
  parseFrappeError: vi.fn((err: any, fallback: string) => err?.message || fallback),
  call: {
    post: vi.fn().mockResolvedValue({ ok: true }),
  },
}));

vi.mock("@ury/ui", () => ({
  Button: ({ children, ...props }: any) => <button {...props}>{children}</button>,
  Input: ({ ...props }: any) => <input {...props} />,
  Dialog: ({ children, open }: any) => open ? <div>{children}</div> : null,
  DialogContent: ({ children }: any) => <div data-testid="dialog-content">{children}</div>,
  showToast: {
    success: vi.fn(),
    error: vi.fn(),
  },
}));

// Stands in for the server's discounted totals.
vi.mock("../lib/register-api", () => ({ previewBillDiscount: vi.fn() }));

vi.mock("../i18n", () => ({
  t: (key: string, params?: any) => {
    if (params) return `${key}: ${JSON.stringify(params)}`;
    return key;
  },
}));

describe("PaymentDialog", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockUsePOSStore.mockReturnValue({
      paymentModes: ["Cash", "Card"],
      fetchPaymentModes: vi.fn(),
      posProfile: { enable_discount: 1, enable_payment_without_printing: 0 },
    });
  });

  it("renders payment dialog", () => {
    render(
      <PaymentDialog
        onClose={vi.fn()}
        grandTotal={1000}
        roundedTotal={1000}
        invoice="INV001"
        customer="CUST001"
        posProfile="POS001"
        table={null}
        cashier="user1"
        owner="user1"
        fetchOrders={vi.fn()}
        clearSelectedOrder={vi.fn()}
      />
    );
    
    expect(screen.getByTestId("dialog-content")).toBeInTheDocument();
  });

  it("displays order summary with subtotal", () => {
    render(
      <PaymentDialog
        onClose={vi.fn()}
        grandTotal={1000}
        roundedTotal={1000}
        invoice="INV001"
        customer="CUST001"
        posProfile="POS001"
        table={null}
        cashier="user1"
        owner="user1"
        fetchOrders={vi.fn()}
        clearSelectedOrder={vi.fn()}
      />
    );
    
    expect(screen.getByText(/payment.subtotal/)).toBeInTheDocument();
  });

  it("displays payment mode labels", () => {
    render(
      <PaymentDialog
        onClose={vi.fn()}
        grandTotal={1000}
        roundedTotal={1000}
        invoice="INV001"
        customer="CUST001"
        posProfile="POS001"
        table={null}
        cashier="user1"
        owner="user1"
        fetchOrders={vi.fn()}
        clearSelectedOrder={vi.fn()}
      />
    );
    
    expect(screen.getByText("Cash")).toBeInTheDocument();
    expect(screen.getByText("Card")).toBeInTheDocument();
  });

  it("renders pay button", () => {
    render(
      <PaymentDialog
        onClose={vi.fn()}
        grandTotal={1000}
        roundedTotal={1000}
        invoice="INV001"
        customer="CUST001"
        posProfile="POS001"
        table={null}
        cashier="user1"
        owner="user1"
        fetchOrders={vi.fn()}
        clearSelectedOrder={vi.fn()}
      />
    );
    
    const buttons = screen.getAllByRole("button");
    expect(buttons.length).toBeGreaterThan(0);
  });

  it("shows discount section when enable_discount is true", () => {
    render(
      <PaymentDialog
        onClose={vi.fn()}
        grandTotal={1000}
        roundedTotal={1000}
        invoice="INV001"
        customer="CUST001"
        posProfile="POS001"
        table={null}
        cashier="user1"
        owner="user1"
        fetchOrders={vi.fn()}
        clearSelectedOrder={vi.fn()}
      />
    );
    
    expect(screen.getByText(/payment.apply_discount/)).toBeInTheDocument();
  });

  it("hides discount section when enable_discount is false", () => {
    mockUsePOSStore.mockReturnValue({
      paymentModes: ["Cash", "Card"],
      fetchPaymentModes: vi.fn(),
      posProfile: { enable_discount: 0 },
    });

    render(
      <PaymentDialog
        onClose={vi.fn()}
        grandTotal={1000}
        roundedTotal={1000}
        invoice="INV001"
        customer="CUST001"
        posProfile="POS001"
        table={null}
        cashier="user1"
        owner="user1"
        fetchOrders={vi.fn()}
        clearSelectedOrder={vi.fn()}
      />
    );
    
    expect(screen.queryByText(/payment.apply_discount/)).not.toBeInTheDocument();
  });

  it("displays table name when provided", () => {
    render(
      <PaymentDialog
        onClose={vi.fn()}
        grandTotal={1000}
        roundedTotal={1000}
        invoice="INV001"
        customer="CUST001"
        posProfile="POS001"
        table="TABLE1"
        tableLabel="Table A"
        cashier="user1"
        owner="user1"
        fetchOrders={vi.fn()}
        clearSelectedOrder={vi.fn()}
      />
    );
    
    expect(screen.getByText("Table A")).toBeInTheDocument();
  });

  it("displays order summary section", () => {
    render(
      <PaymentDialog
        onClose={vi.fn()}
        grandTotal={1000}
        roundedTotal={1000}
        invoice="INV001"
        customer="CUST001"
        posProfile="POS001"
        table={null}
        cashier="user1"
        owner="user1"
        fetchOrders={vi.fn()}
        clearSelectedOrder={vi.fn()}
      />
    );
    
    expect(screen.getByText(/payment.order_summary/)).toBeInTheDocument();
  });

  it("shows print invoice checkbox checked by default when enable_payment_without_printing is 1", () => {
    mockUsePOSStore.mockReturnValue({
      paymentModes: ["Cash", "Card"],
      fetchPaymentModes: vi.fn(),
      posProfile: { enable_discount: 1, enable_payment_without_printing: 1 },
    });

    render(
      <PaymentDialog
        onClose={vi.fn()}
        grandTotal={1000}
        roundedTotal={1000}
        invoice="INV001"
        customer="CUST001"
        posProfile="POS001"
        table={null}
        cashier="user1"
        owner="user1"
        fetchOrders={vi.fn()}
        clearSelectedOrder={vi.fn()}
      />
    );

    const checkbox = screen.getByRole("checkbox") as HTMLInputElement;
    expect(checkbox).toBeInTheDocument();
    expect(checkbox.checked).toBe(true);
  });

  it("hides print invoice checkbox when enable_payment_without_printing is 0", () => {
    mockUsePOSStore.mockReturnValue({
      paymentModes: ["Cash", "Card"],
      fetchPaymentModes: vi.fn(),
      posProfile: { enable_discount: 1, enable_payment_without_printing: 0 },
    });

    render(
      <PaymentDialog
        onClose={vi.fn()}
        grandTotal={1000}
        roundedTotal={1000}
        invoice="INV001"
        customer="CUST001"
        posProfile="POS001"
        table={null}
        cashier="user1"
        owner="user1"
        fetchOrders={vi.fn()}
        clearSelectedOrder={vi.fn()}
      />
    );

    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  });

  it("prints invoice and completes payment when print invoice is checked", async () => {
    mockUsePOSStore.mockReturnValue({
      paymentModes: ["Cash"],
      fetchPaymentModes: vi.fn(),
      posProfile: { enable_discount: 1, enable_payment_without_printing: 1, print_format: "Standard" },
    });

    render(
      <PaymentDialog
        onClose={vi.fn()}
        grandTotal={1000}
        roundedTotal={1000}
        invoice="INV001"
        customer="CUST001"
        posProfile="POS001"
        table={null}
        cashier="user1"
        owner="user1"
        fetchOrders={vi.fn()}
        clearSelectedOrder={vi.fn()}
      />
    );

    const checkbox = screen.getByRole("checkbox");
    expect((checkbox as HTMLInputElement).checked).toBe(true);

    const payButton = screen.getByText(/payment.pay_button/);
    fireEvent.click(payButton);

    await waitFor(() => {
      // Step 1: make_invoice with submit_invoice: 0
      expect(call.post).toHaveBeenCalledWith(
        "ury.ury.doctype.ury_order.ury_order.make_invoice",
        expect.objectContaining({ submit_invoice: 0 })
      );
      // Step 2: printOrder called
      expect(printOrder).toHaveBeenCalledWith(
        expect.objectContaining({ orderId: "INV001" })
      );
      // Step 3: submit_order_invoice called
      expect(call.post).toHaveBeenCalledWith(
        "ury.ury.doctype.ury_order.ury_order.submit_order_invoice",
        { invoice: "INV001" }
      );
    });
  });

  it("does not complete payment if print fails when print invoice is checked", async () => {
    mockUsePOSStore.mockReturnValue({
      paymentModes: ["Cash"],
      fetchPaymentModes: vi.fn(),
      posProfile: { enable_discount: 1, enable_payment_without_printing: 1, print_format: "Standard" },
    });

    vi.mocked(printOrder).mockRejectedValueOnce(new Error("Printer is offline"));

    render(
      <PaymentDialog
        onClose={vi.fn()}
        grandTotal={1000}
        roundedTotal={1000}
        invoice="INV001"
        customer="CUST001"
        posProfile="POS001"
        table={null}
        cashier="user1"
        owner="user1"
        fetchOrders={vi.fn()}
        clearSelectedOrder={vi.fn()}
      />
    );

    const payButton = screen.getByText(/payment.pay_button/);
    fireEvent.click(payButton);

    await waitFor(() => {
      // Step 1 was called
      expect(call.post).toHaveBeenCalledWith(
        "ury.ury.doctype.ury_order.ury_order.make_invoice",
        expect.objectContaining({ submit_invoice: 0 })
      );
      // print was called
      expect(printOrder).toHaveBeenCalled();
      // submit_order_invoice was NOT called!
      expect(call.post).not.toHaveBeenCalledWith(
        "ury.ury.doctype.ury_order.ury_order.submit_order_invoice",
        expect.anything()
      );
    });
  });

  it("completes payment directly without printing when enable_payment_without_printing is 1 and print invoice is unchecked", async () => {
    mockUsePOSStore.mockReturnValue({
      paymentModes: ["Cash"],
      fetchPaymentModes: vi.fn(),
      posProfile: { enable_discount: 1, enable_payment_without_printing: 1, print_format: "Standard" },
    });

    render(
      <PaymentDialog
        onClose={vi.fn()}
        grandTotal={1000}
        roundedTotal={1000}
        invoice="INV001"
        customer="CUST001"
        posProfile="POS001"
        table={null}
        cashier="user1"
        owner="user1"
        fetchOrders={vi.fn()}
        clearSelectedOrder={vi.fn()}
        order={{ invoice_printed: 0 }}
      />
    );

    const checkbox = screen.getByRole("checkbox");
    fireEvent.click(checkbox);
    expect((checkbox as HTMLInputElement).checked).toBe(false);

    const payButton = screen.getByText(/payment.pay_button/);
    fireEvent.click(payButton);

    await waitFor(() => {
      // Payment completes directly without printing and without error
      expect(call.post).toHaveBeenCalledWith(
        "ury.ury.doctype.ury_order.ury_order.make_invoice",
        expect.objectContaining({ submit_invoice: 1 })
      );
    });
    expect(printOrder).not.toHaveBeenCalled();
    expect(showToast.error).not.toHaveBeenCalled();
  });

  it("does not call printOrder when enable_payment_without_printing is 0 and Pay is clicked", async () => {
    mockUsePOSStore.mockReturnValue({
      paymentModes: ["Cash"],
      fetchPaymentModes: vi.fn(),
      posProfile: { enable_discount: 1, enable_payment_without_printing: 0, print_format: "Standard" },
    });

    render(
      <PaymentDialog
        onClose={vi.fn()}
        grandTotal={1000}
        roundedTotal={1000}
        invoice="INV001"
        customer="CUST001"
        posProfile="POS001"
        table={null}
        cashier="user1"
        owner="user1"
        fetchOrders={vi.fn()}
        clearSelectedOrder={vi.fn()}
        order={{ invoice_printed: 1 }}
      />
    );

    // Checkbox is hidden when the flag is disabled
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();

    const payButton = screen.getByText(/payment.pay_button/);
    fireEvent.click(payButton);

    await waitFor(() => {
      // Submits directly with no duplicate reprint
      expect(call.post).toHaveBeenCalledWith(
        "ury.ury.doctype.ury_order.ury_order.make_invoice",
        expect.objectContaining({ submit_invoice: 1 })
      );
    });
    expect(printOrder).not.toHaveBeenCalled();
    expect(call.post).not.toHaveBeenCalledWith(
      "ury.ury.doctype.ury_order.ury_order.submit_order_invoice",
      expect.anything()
    );
  });

  it("keeps Pay disabled when no payment amount is entered", () => {
    // Non-default mode: "Cash" is auto-filled with the total on mount
    mockUsePOSStore.mockReturnValue({
      paymentModes: ["Card"],
      fetchPaymentModes: vi.fn(),
      posProfile: { enable_discount: 1, enable_payment_without_printing: 1, print_format: "Standard" },
    });

    render(
      <PaymentDialog
        onClose={vi.fn()}
        grandTotal={1000}
        roundedTotal={1000}
        invoice="INV001"
        customer="CUST001"
        posProfile="POS001"
        table={null}
        cashier="user1"
        owner="user1"
        fetchOrders={vi.fn()}
        clearSelectedOrder={vi.fn()}
        order={{ invoice_printed: 1 }}
      />
    );

    const input = screen.getByPlaceholderText("payment.amount_placeholder");
    expect((input as HTMLInputElement).value).toBe("");
    expect(screen.getByText(/payment.pay_button/).closest("button")).toBeDisabled();
  });

  it("blocks a short payment and shows the shortfall", () => {
    mockUsePOSStore.mockReturnValue({
      paymentModes: ["Cash"],
      fetchPaymentModes: vi.fn(),
      posProfile: { enable_payment_without_printing: 1 },
    });

    render(
      <PaymentDialog
        onClose={vi.fn()}
        grandTotal={1000}
        roundedTotal={1000}
        invoice="INV001"
        customer="CUST001"
        posProfile="POS001"
        table={null}
        cashier="user1"
        owner="user1"
        fetchOrders={vi.fn()}
        clearSelectedOrder={vi.fn()}
      />
    );
    fireEvent.change(screen.getByPlaceholderText("payment.amount_placeholder"), {
      target: { value: "997" },
    });

    expect(screen.getByText(/payment.short_by/)).toBeInTheDocument();
    expect(screen.getByText(/payment.pay_button/).closest("button")).toBeDisabled();
  });

  it("enables Pay for a short amount only when the profile allows partial payment, and submits it", async () => {
    mockUsePOSStore.mockReturnValue({
      paymentModes: ["Cash"],
      fetchPaymentModes: vi.fn(),
      posProfile: { enable_discount: 1, enable_payment_without_printing: 1, print_format: "Standard", allow_partial_payment: 1 },
    });

    render(
      <PaymentDialog
        onClose={vi.fn()}
        grandTotal={1000}
        roundedTotal={1000}
        invoice="INV001"
        customer="CUST001"
        posProfile="POS001"
        table={null}
        cashier="user1"
        owner="user1"
        fetchOrders={vi.fn()}
        clearSelectedOrder={vi.fn()}
        order={{ invoice_printed: 1 }}
      />
    );

    // Uncheck print-first so the single make_invoice submit path is used
    fireEvent.click(screen.getByRole("checkbox"));

    fireEvent.change(screen.getByPlaceholderText("payment.amount_placeholder"), {
      target: { value: "997" },
    });

    // Short-by status is still shown...
    expect(screen.getByText(/payment.short_by/)).toBeInTheDocument();

    // ...but Pay is not blocked, since the profile allows partial payment
    const payButton = screen.getByText(/payment.pay_button/).closest("button") as HTMLButtonElement;
    expect(payButton).not.toBeDisabled();

    fireEvent.click(payButton);

    await waitFor(() => {
      expect(call.post).toHaveBeenCalledWith(
        "ury.ury.doctype.ury_order.ury_order.make_invoice",
        expect.objectContaining({
          submit_invoice: 1,
          payments: [{ mode_of_payment: "Cash", amount: 997 }],
        })
      );
    });
  });

  it("completes payment directly if print invoice is unchecked but invoice was already printed", async () => {
    mockUsePOSStore.mockReturnValue({
      paymentModes: ["Cash"],
      fetchPaymentModes: vi.fn(),
      posProfile: { enable_discount: 1, enable_payment_without_printing: 1, print_format: "Standard" },
    });

    render(
      <PaymentDialog
        onClose={vi.fn()}
        grandTotal={1000}
        roundedTotal={1000}
        invoice="INV001"
        customer="CUST001"
        posProfile="POS001"
        table={null}
        cashier="user1"
        owner="user1"
        fetchOrders={vi.fn()}
        clearSelectedOrder={vi.fn()}
        order={{ invoice_printed: 1 }}
      />
    );

    const checkbox = screen.getByRole("checkbox");
    fireEvent.click(checkbox);
    expect((checkbox as HTMLInputElement).checked).toBe(false);

    const payButton = screen.getByText(/payment.pay_button/);
    fireEvent.click(payButton);

    await waitFor(() => {
      expect(call.post).toHaveBeenCalledWith(
        "ury.ury.doctype.ury_order.ury_order.make_invoice",
        expect.objectContaining({ submit_invoice: 1 })
      );
    });
  });
});

describe("discount type", () => {
  const renderDialog = (overrides: Record<string, any> = {}) =>
    render(
      <PaymentDialog
        onClose={vi.fn()}
        grandTotal={1000}
        roundedTotal={1000}
        invoice="INV001"
        customer="CUST001"
        posProfile="POS001"
        table={null}
        cashier="user1"
        owner="user1"
        fetchOrders={vi.fn()}
        clearSelectedOrder={vi.fn()}
        {...overrides}
      />
    );

  beforeEach(() => {
    vi.clearAllMocks();
    mockUsePOSStore.mockReturnValue({
      paymentModes: ["Cash"],
      fetchPaymentModes: vi.fn(),
      posProfile: { enable_discount: 1, enable_payment_without_printing: 0 },
    });
  });

  const serverTotals = (bill: number) =>
    vi.mocked(previewBillDiscount).mockImplementation(async (_invoice, _type, value) => ({
      discount_amount: value,
      net_total: bill - value,
      total_taxes: 0,
      grand_total: bill - value,
      rounded_total: bill - value,
    }));

  it("defaults to percentage", () => {
    renderDialog();

    expect(
      screen.getByRole("button", { name: "payment.discount_type_percentage" })
    ).toHaveAttribute("aria-pressed", "true");
    expect(
      screen.getByRole("button", { name: "payment.discount_type_amount" })
    ).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByPlaceholderText("payment.discount_placeholder")).toBeInTheDocument();
  });

  it("applies a fixed amount discount in amount mode", async () => {
    serverTotals(1000);
    renderDialog({ grandTotal: 1000, roundedTotal: 1000 });

    fireEvent.click(screen.getByText("payment.discount_type_amount"));
    fireEvent.change(screen.getByPlaceholderText("payment.discount_amount_placeholder"), {
      target: { value: "150" },
    });
    fireEvent.click(screen.getByText("common.apply"));

    expect(await screen.findByText("-Rs. 150.00")).toBeInTheDocument();
  });

  it("rejects an amount above the bill total", () => {
    renderDialog({ grandTotal: 1000, roundedTotal: 1000 });

    fireEvent.click(screen.getByText("payment.discount_type_amount"));
    fireEvent.change(screen.getByPlaceholderText("payment.discount_amount_placeholder"), {
      target: { value: "1500" },
    });
    fireEvent.click(screen.getByText("common.apply"));

    expect(screen.getByText("errors.discount_amount_exceeds_total")).toBeInTheDocument();
    expect(screen.queryByText("-Rs. 1500.00")).not.toBeInTheDocument();
  });

  it("sends discountType with the amount in the payload", async () => {
    serverTotals(1000);
    renderDialog({ grandTotal: 1000, roundedTotal: 1000, order: { invoice_printed: 1 } });

    fireEvent.click(screen.getByText("payment.discount_type_amount"));
    fireEvent.change(screen.getByPlaceholderText("payment.discount_amount_placeholder"), {
      target: { value: "100" },
    });
    fireEvent.click(screen.getByText("common.apply"));
    await screen.findByText("-Rs. 100.00");

    fireEvent.change(screen.getByPlaceholderText("payment.amount_placeholder"), {
      target: { value: "900" },
    });
    fireEvent.click(screen.getByText(/payment.pay_button/));

    await waitFor(() => {
      expect(call.post).toHaveBeenCalledWith(
        "ury.ury.doctype.ury_order.ury_order.make_invoice",
        expect.objectContaining({ additionalDiscount: 100, discountType: "amount" })
      );
    });
  });

  it.each([
    ["amount", "payment.discount_amount_placeholder"],
    ["percentage", "payment.discount_placeholder"],
  ])("does not send a %s discount edited after Apply", async (mode, placeholder) => {
    mockUsePOSStore.mockReturnValue({
      paymentModes: ["Cash"],
      fetchPaymentModes: vi.fn(),
      posProfile: { enable_discount: 1, enable_payment_without_printing: 1 },
    });
    renderDialog({ grandTotal: 20, roundedTotal: 20, order: { invoice_printed: 1 } });

    if (mode === "amount") fireEvent.click(screen.getByText("payment.discount_type_amount"));
    const input = screen.getByPlaceholderText(placeholder);
    fireEvent.change(input, { target: { value: "10" } });
    fireEvent.click(screen.getByText("common.apply"));
    fireEvent.change(input, { target: { value: "3" } });

    // The edited value is not applied, so the total goes back to the full bill
    expect(screen.queryByText(/^-Rs\./)).not.toBeInTheDocument();
    fireEvent.click(screen.getByText(/payment.pay_button/));

    await waitFor(() => {
      expect(call.post).toHaveBeenCalledWith(
        "ury.ury.doctype.ury_order.ury_order.make_invoice",
        expect.objectContaining({
          additionalDiscount: null,
          payments: [{ mode_of_payment: "Cash", amount: 20 }],
        })
      );
    });
  });

  it("sends the re-applied discount with a matching payment", async () => {
    serverTotals(20);
    mockUsePOSStore.mockReturnValue({
      paymentModes: ["Cash"],
      fetchPaymentModes: vi.fn(),
      posProfile: { enable_discount: 1, enable_payment_without_printing: 1 },
    });
    renderDialog({ grandTotal: 20, roundedTotal: 20, order: { invoice_printed: 1 } });

    fireEvent.click(screen.getByText("payment.discount_type_amount"));
    const input = screen.getByPlaceholderText("payment.discount_amount_placeholder");
    fireEvent.change(input, { target: { value: "10" } });
    fireEvent.click(screen.getByText("common.apply"));
    fireEvent.change(input, { target: { value: "3" } });
    fireEvent.click(screen.getByText("common.apply"));
    await screen.findByText("-Rs. 3.00");
    fireEvent.click(screen.getByText(/payment.pay_button/));

    await waitFor(() => {
      expect(call.post).toHaveBeenCalledWith(
        "ury.ury.doctype.ury_order.ury_order.make_invoice",
        expect.objectContaining({
          additionalDiscount: 3,
          discountType: "amount",
          payments: [{ mode_of_payment: "Cash", amount: 17 }],
        })
      );
    });
  });

  it("shows the POS currency symbol on the amount toggle, in line with the heading", () => {
    mockUsePOSStore.mockReturnValue({
      paymentModes: ["Cash"],
      fetchPaymentModes: vi.fn(),
      posProfile: { enable_discount: 1, enable_payment_without_printing: 0 },
      currencySymbol: "AED",
    });
    renderDialog();

    const amountToggle = screen.getByRole("button", { name: "payment.discount_type_amount" });
    expect(amountToggle).toHaveTextContent("AED");
    const heading = screen.getByRole("heading", { name: "payment.apply_discount" });
    expect(heading.parentElement).toContainElement(amountToggle);
  });

  it("opens in amount mode when reopened with a fixed discount amount", () => {
    renderDialog({ discountAmount: 50 });

    expect(
      screen.getByRole("button", { name: "payment.discount_type_amount" })
    ).toHaveAttribute("aria-pressed", "true");
    const input = screen.getByPlaceholderText("payment.discount_amount_placeholder") as HTMLInputElement;
    expect(input.value).toBe("50");
  });
});


