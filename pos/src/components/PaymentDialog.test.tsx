import { describe, expect, it, vi, beforeEach } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import PaymentDialog from "./PaymentDialog";
import { printOrder } from "../lib/print";
import { call } from "@ury/core";
import { showToast } from "@ury/ui";

const mockUsePOSStore = vi.fn();

vi.mock("../store/pos-store", () => ({
  usePOSStore: () => mockUsePOSStore(),
}));

vi.mock("../lib/print", () => ({
  printOrder: vi.fn().mockResolvedValue("qz"),
}));

vi.mock("@ury/core", () => ({
  formatCurrency: (amount: number) => `Rs. ${amount.toFixed(2)}`,
  parseFrappeError: vi.fn((err: any, fallback: string) => err?.message || fallback),
  call: {
    get: vi.fn(),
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

vi.mock("../i18n", () => ({
  t: (key: string, params?: any) => {
    if (params) return `${key}: ${JSON.stringify(params)}`;
    return key;
  },
}));

const TOTALS_METHOD = "ury.ury.doctype.ury_order.ury_order.get_payment_totals";

/** Answers like the server for a bill of `subtotal`, rounded to a whole number by default. */
const mockServerTotals = (subtotal: number, round: (value: number) => number = Math.round) =>
  vi.mocked(call.get).mockImplementation(async (_path: string, params: any) => {
    const value = params.additionalDiscount ?? 0;
    const discount = params.discountType === "amount" ? value : (subtotal * value) / 100;
    return { message: { subtotal, discount, payable: round(subtotal - discount) } };
  });

const clickPay = async () => {
  const payButton = screen.getByText(/payment.pay_button/).closest("button") as HTMLButtonElement;
  await waitFor(() => expect(payButton).not.toBeDisabled());
  fireEvent.click(payButton);
};

describe("PaymentDialog", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockServerTotals(1000);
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

    await clickPay();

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

    await clickPay();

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

    await clickPay();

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

    await clickPay();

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

  it("keeps Pay disabled when no payment amount is entered", async () => {
    // Non-default mode: "Cash" is auto-filled with the total on mount
    mockUsePOSStore.mockReturnValue({
      paymentModes: ["Card"],
      fetchPaymentModes: vi.fn(),
      posProfile: { enable_discount: 1, enable_payment_without_printing: 1, print_format: "Standard" },
    });

    render(
      <PaymentDialog
        onClose={vi.fn()}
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

    await screen.findByText(/payment.pay_button.*1000/);
    const input = screen.getByPlaceholderText("payment.amount_placeholder");
    expect((input as HTMLInputElement).value).toBe("");
    expect(screen.getByText(/payment.pay_button/).closest("button")).toBeDisabled();
  });

  it("enables Pay when the entered amount is short of the total and submits it", async () => {
    mockUsePOSStore.mockReturnValue({
      paymentModes: ["Cash"],
      fetchPaymentModes: vi.fn(),
      posProfile: { enable_discount: 1, enable_payment_without_printing: 1, print_format: "Standard" },
    });

    render(
      <PaymentDialog
        onClose={vi.fn()}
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

    await waitFor(() =>
      expect(screen.getByPlaceholderText("payment.amount_placeholder")).not.toBeDisabled()
    );
    fireEvent.change(screen.getByPlaceholderText("payment.amount_placeholder"), {
      target: { value: "997" },
    });

    // Short-by status is still shown...
    expect(await screen.findByText(/payment.short_by/)).toBeInTheDocument();

    // ...but Pay is not blocked by the shortfall
    await clickPay();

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

    await clickPay();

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
    mockServerTotals(1000);
    mockUsePOSStore.mockReturnValue({
      paymentModes: ["Cash"],
      fetchPaymentModes: vi.fn(),
      posProfile: { enable_discount: 1, enable_payment_without_printing: 0 },
    });
  });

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
    renderDialog();

    fireEvent.click(screen.getByText("payment.discount_type_amount"));
    fireEvent.change(screen.getByPlaceholderText("payment.discount_amount_placeholder"), {
      target: { value: "150" },
    });
    fireEvent.click(screen.getByText("common.apply"));

    expect(await screen.findByText("-Rs. 150.00")).toBeInTheDocument();
  });

  it("rejects an amount above the bill total", async () => {
    renderDialog();
    await screen.findByText(/payment.pay_button.*1000/);

    fireEvent.click(screen.getByText("payment.discount_type_amount"));
    fireEvent.change(screen.getByPlaceholderText("payment.discount_amount_placeholder"), {
      target: { value: "1500" },
    });
    fireEvent.click(screen.getByText("common.apply"));

    expect(screen.getByText("errors.discount_amount_exceeds_total")).toBeInTheDocument();
    expect(screen.queryByText("-Rs. 1500.00")).not.toBeInTheDocument();
  });

  it("sends discountType with the amount in the payload", async () => {
    renderDialog({ order: { invoice_printed: 1 } });

    fireEvent.click(screen.getByText("payment.discount_type_amount"));
    fireEvent.change(screen.getByPlaceholderText("payment.discount_amount_placeholder"), {
      target: { value: "100" },
    });
    fireEvent.click(screen.getByText("common.apply"));

    await screen.findByText("-Rs. 100.00");
    fireEvent.change(screen.getByPlaceholderText("payment.amount_placeholder"), {
      target: { value: "900" },
    });
    await clickPay();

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
    mockServerTotals(20);
    renderDialog({ order: { invoice_printed: 1 } });

    if (mode === "amount") fireEvent.click(screen.getByText("payment.discount_type_amount"));
    const input = screen.getByPlaceholderText(placeholder);
    fireEvent.change(input, { target: { value: "10" } });
    fireEvent.click(screen.getByText("common.apply"));
    fireEvent.change(input, { target: { value: "3" } });

    // The edited value is not applied, so the total goes back to the full bill
    await waitFor(() => expect(screen.queryByText(/^-Rs\./)).not.toBeInTheDocument());
    await clickPay();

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
    mockUsePOSStore.mockReturnValue({
      paymentModes: ["Cash"],
      fetchPaymentModes: vi.fn(),
      posProfile: { enable_discount: 1, enable_payment_without_printing: 1 },
    });
    mockServerTotals(20);
    renderDialog({ order: { invoice_printed: 1 } });

    fireEvent.click(screen.getByText("payment.discount_type_amount"));
    const input = screen.getByPlaceholderText("payment.discount_amount_placeholder");
    fireEvent.change(input, { target: { value: "10" } });
    fireEvent.click(screen.getByText("common.apply"));
    fireEvent.change(input, { target: { value: "3" } });
    fireEvent.click(screen.getByText("common.apply"));
    await clickPay();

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

  describe("limits", () => {
    const applyDiscount = async (type: "percentage" | "amount", value: string) => {
      mockServerTotals(500);
      mockUsePOSStore.mockReturnValue({
        paymentModes: ["Cash"],
        fetchPaymentModes: vi.fn(),
        posProfile: { enable_discount: 1, enable_payment_without_printing: 1, max_discount_percentage: 10 },
      });
      renderDialog();
      await waitFor(() => expect(screen.getByPlaceholderText("payment.amount_placeholder")).not.toBeDisabled());
      if (type === "amount") fireEvent.click(screen.getByRole("button", { name: "payment.discount_type_amount" }));
      const placeholder = type === "amount" ? "payment.discount_amount_placeholder" : "payment.discount_placeholder";
      fireEvent.change(screen.getByPlaceholderText(placeholder), { target: { value } });
      fireEvent.click(screen.getByText("common.apply"));
    };

    it.each([
      ["percentage", "15"],
      ["amount", "60"],
    ] as const)("refuses a %s of %s above the limit", async (type, value) => {
      await applyDiscount(type, value);
      expect(screen.getByText('errors.discount_above_limit: {"limit":"10%"}')).toBeInTheDocument();
      expect(screen.queryByText(/^-Rs\./)).not.toBeInTheDocument();
    });

    it("applies a discount within the limit and shows it", async () => {
      await applyDiscount("percentage", "8");
      expect(screen.getByText('payment.discount_limit_hint: {"limit":"10%"}')).toBeInTheDocument();
      expect(await screen.findByText("-Rs. 40.00")).toBeInTheDocument();
    });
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

describe("bill total", () => {
  const renderDialog = (overrides: Record<string, any> = {}) =>
    render(
      <PaymentDialog
        onClose={vi.fn()}
        invoice="INV001"
        customer="CUST001"
        posProfile="POS001"
        table="T1"
        cashier="user1"
        owner="user1"
        fetchOrders={vi.fn()}
        clearSelectedOrder={vi.fn()}
        order={{ invoice_printed: 1 }}
        {...overrides}
      />
    );

  const applyDiscount = (value: string) => {
    fireEvent.change(screen.getByPlaceholderText("payment.discount_placeholder"), { target: { value } });
    fireEvent.click(screen.getByText("common.apply"));
  };
  const cashInput = () => screen.getByPlaceholderText("payment.amount_placeholder") as HTMLInputElement;
  const payButton = () => screen.getByText(/payment.pay_button/).closest("button") as HTMLButtonElement;

  beforeEach(() => {
    vi.clearAllMocks();
    mockUsePOSStore.mockReturnValue({
      paymentModes: ["Cash"],
      fetchPaymentModes: vi.fn(),
      posProfile: { enable_discount: 1, enable_payment_without_printing: 0 },
    });
  });

  it("collects the server total after a discount instead of rounding up", async () => {
    mockServerTotals(99);
    renderDialog();
    await waitFor(() => expect(cashInput().value).toBe("99"));

    applyDiscount("10"); // 89.10: the server rounds to 89, the screen used to ask for 90
    await waitFor(() => expect(cashInput().value).toBe("89"));
    expect(call.get).toHaveBeenLastCalledWith(TOTALS_METHOD, {
      invoice: "INV001",
      pos_profile: "POS001",
      table: "T1",
      additionalDiscount: 10,
      discountType: "percentage",
    });

    await clickPay();
    await waitFor(() =>
      expect(call.post).toHaveBeenCalledWith(
        "ury.ury.doctype.ury_order.ury_order.make_invoice",
        expect.objectContaining({
          additionalDiscount: 10,
          payments: [{ mode_of_payment: "Cash", amount: 89 }],
        })
      )
    );
  });

  it("keeps the decimals of a bill that is not rounded", async () => {
    mockServerTotals(2.31, (value) => value);
    renderDialog();

    await waitFor(() => expect(cashInput().value).toBe("2.31"));
    expect(screen.queryByText("payment.adjustment")).not.toBeInTheDocument();
  });

  it("does not show change when split decimal payments add up to the total", async () => {
    mockUsePOSStore.mockReturnValue({
      paymentModes: ["Card", "UPI"],
      fetchPaymentModes: vi.fn(),
      posProfile: { enable_discount: 1, enable_payment_without_printing: 0 },
    });
    mockServerTotals(0.3, (value) => value);
    renderDialog();
    await screen.findByText(/payment.pay_button.*0.30/);

    const [card, upi] = screen.getAllByPlaceholderText("payment.amount_placeholder");
    fireEvent.change(card, { target: { value: "0.1" } });
    fireEvent.change(upi, { target: { value: "0.2" } }); // 0.1 + 0.2 is 0.30000000000000004

    expect(screen.queryByText(/payment.change_due/)).not.toBeInTheDocument();
    expect(screen.queryByText(/payment.short_by/)).not.toBeInTheDocument();
  });

  it("blocks Pay until the total of a new discount has loaded", async () => {
    mockServerTotals(1000);
    renderDialog();
    await waitFor(() => expect(payButton()).not.toBeDisabled());

    let answer: (value: any) => void = () => {};
    vi.mocked(call.get).mockReturnValueOnce(new Promise((resolve) => (answer = resolve)) as any);
    applyDiscount("10");
    expect(payButton()).toBeDisabled();

    answer({ message: { subtotal: 1000, discount: 100, payable: 900 } });
    await waitFor(() => expect(cashInput().value).toBe("900"));
    expect(payButton()).not.toBeDisabled();
  });

  it("goes back to the full bill when the server refuses the discount", async () => {
    mockServerTotals(1000);
    renderDialog();
    await waitFor(() => expect(payButton()).not.toBeDisabled());

    vi.mocked(call.get).mockRejectedValueOnce(new Error("Discount not allowed"));
    applyDiscount("10");

    expect(await screen.findByText("Discount not allowed")).toBeInTheDocument();
    await clickPay();
    await waitFor(() =>
      expect(call.post).toHaveBeenCalledWith(
        "ury.ury.doctype.ury_order.ury_order.make_invoice",
        expect.objectContaining({
          additionalDiscount: null,
          payments: [{ mode_of_payment: "Cash", amount: 1000 }],
        })
      )
    );
  });

  it("shows an error and blocks Pay when the total cannot be loaded", async () => {
    vi.mocked(call.get).mockRejectedValue(new Error("Offline"));
    renderDialog();

    expect(await screen.findByText("Offline")).toBeInTheDocument();
    expect(cashInput()).toBeDisabled();
    expect(payButton()).toBeDisabled();
  });
});
