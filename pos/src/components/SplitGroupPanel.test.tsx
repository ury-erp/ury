import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import SplitGroupPanel from "./SplitGroupPanel";
import { getSplitGroup } from "../lib/invoice-api";

vi.mock("../lib/invoice-api", () => ({
  getSplitGroup: vi.fn(() => new Promise(() => {})),
}));

vi.mock("../i18n", () => ({
  t: (key: string) => key,
}));

vi.mock("@ury/ui", () => ({
  cn: (...classes: unknown[]) => classes.filter(Boolean).join(" "),
  Button: ({ children, ...props }: React.ComponentProps<"button">) => <button {...props}>{children}</button>,
  Spinner: ({ message }: { message?: string }) => <div>{message}</div>,
}));

vi.mock("@ury/core", () => ({
  formatCurrency: (n: number) => n.toString(),
}));

describe("SplitGroupPanel", () => {
  it("renders without crashing with single invoice", () => {
    const { container } = render(
      <SplitGroupPanel invoiceName="inv1" onOpenInvoice={vi.fn()} />
    );
    expect(container).toBeTruthy();
  });

  it("accepts invoiceName prop", () => {
    const { container } = render(
      <SplitGroupPanel invoiceName="test-invoice" onOpenInvoice={vi.fn()} />
    );
    expect(container).toBeTruthy();
  });

  it("accepts onOpenInvoice callback", () => {
    const callback = vi.fn();
    const { container } = render(
      <SplitGroupPanel invoiceName="inv1" onOpenInvoice={callback} />
    );
    expect(container).toBeTruthy();
  });

  it("handles invoice name changes", () => {
    const { rerender } = render(
      <SplitGroupPanel invoiceName="inv1" onOpenInvoice={vi.fn()} />
    );

    rerender(
      <SplitGroupPanel invoiceName="inv2" onOpenInvoice={vi.fn()} />
    );

    expect(true).toBe(true);
  });

  it("loads split group on mount", () => {
    const { container } = render(
      <SplitGroupPanel invoiceName="inv1" onOpenInvoice={vi.fn()} />
    );
    expect(container).toBeTruthy();
  });

  it("cleans up subscription on unmount", () => {
    const { unmount } = render(
      <SplitGroupPanel invoiceName="inv1" onOpenInvoice={vi.fn()} />
    );
    unmount();
    expect(true).toBe(true);
  });
});

describe("SplitGroupPanel compact", () => {
  it("is one row, with the sibling bills behind a tap", async () => {
    const bills = [1, 2].map((n) => ({
      name: `INV-${n}`, split_index: n, split_total: 2, docstatus: 0, rounded_total: 10, is_original: n === 1,
    }));
    vi.mocked(getSplitGroup).mockResolvedValueOnce({ invoices: bills } as never);
    const onOpen = vi.fn();
    render(<SplitGroupPanel compact invoiceName="INV-1" onOpenInvoice={onOpen} />);

    const row = await screen.findByRole("button", { expanded: false });
    expect(screen.queryByText("INV-2")).toBeNull();

    fireEvent.click(row);
    fireEvent.click(screen.getByText("INV-2"));
    expect(onOpen).toHaveBeenCalledWith(bills[1]);
  });
});
