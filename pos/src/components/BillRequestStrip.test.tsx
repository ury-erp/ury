import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ComponentProps } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { showToast } from "@ury/ui";
import type { POSInvoice } from "../lib/invoice-api";
import BillRequestStrip from "./BillRequestStrip";
import {
  acknowledgeServiceRequest,
  listOpenServiceRequests,
  resolveServiceRequest,
} from "../lib/service-request-api";

vi.mock("@ury/ui", () => ({
  Button: ({ children, onClick, disabled }: ComponentProps<"button">) => (
    <button onClick={onClick} disabled={disabled}>{children}</button>
  ),
  showToast: { error: vi.fn() },
}));
vi.mock("../i18n", () => ({ t: (key: string) => key }));
vi.mock("../lib/service-request-api", () => ({
  listOpenServiceRequests: vi.fn(),
  acknowledgeServiceRequest: vi.fn().mockResolvedValue({}),
  resolveServiceRequest: vi.fn().mockResolvedValue({}),
}));

const request = (over: Record<string, unknown> = {}) => ({
  name: "REQ-1",
  request_type: "Bill" as const,
  table: "T1",
  status: "Open" as const,
  requested_at: "2026-12-30 12:00:00",
  ...over,
});

const bill = (name: string) => ({ name }) as POSInvoice;

function setup(bills: POSInvoice[] = [bill("INV-1")]) {
  const findBills = vi.fn().mockResolvedValue(bills);
  const onOpenBill = vi.fn();
  const view = render(<BillRequestStrip branch="Main" findBills={findBills} onOpenBill={onOpenBill} />);
  return { findBills, onOpenBill, ...view };
}

describe("BillRequestStrip", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(listOpenServiceRequests).mockResolvedValue([request()]);
  });

  it("shows nothing when only assistance is requested", async () => {
    vi.mocked(listOpenServiceRequests).mockResolvedValue([request({ request_type: "Assistance" })]);
    const { container } = setup();

    await waitFor(() => expect(listOpenServiceRequests).toHaveBeenCalledWith("Main"));
    expect(container).toBeEmptyDOMElement();
  });

  it("says so when the requests cannot be read", async () => {
    vi.mocked(listOpenServiceRequests).mockRejectedValue(new Error("nope"));
    setup();

    expect(await screen.findByText("bill_requests.unavailable")).toBeInTheDocument();
  });

  it("opens the table's only bill", async () => {
    const { findBills, onOpenBill } = setup();

    await userEvent.click(await screen.findByRole("button", { name: "bill_requests.open_bill" }));

    expect(findBills).toHaveBeenCalledWith("T1");
    expect(onOpenBill).toHaveBeenCalledWith(bill("INV-1"));
  });

  it("asks which bill when the table has several", async () => {
    const { onOpenBill } = setup([bill("INV-1"), bill("INV-2")]);

    await userEvent.click(await screen.findByRole("button", { name: "bill_requests.open_bill" }));
    expect(onOpenBill).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "INV-2" }));

    expect(onOpenBill).toHaveBeenCalledWith(bill("INV-2"));
  });

  it("reports a table with no open bill", async () => {
    setup([]);

    await userEvent.click(await screen.findByRole("button", { name: "bill_requests.open_bill" }));

    await waitFor(() => expect(showToast.error).toHaveBeenCalledWith("bill_requests.no_open_bill"));
  });

  it("acknowledges an open request, then offers to close it", async () => {
    vi.mocked(listOpenServiceRequests)
      .mockResolvedValueOnce([request()])
      .mockResolvedValueOnce([request({ status: "Acknowledged" })])
      .mockResolvedValue([]);
    setup();

    await userEvent.click(await screen.findByRole("button", { name: "bill_requests.acknowledge" }));
    expect(acknowledgeServiceRequest).toHaveBeenCalledWith("REQ-1");
    await userEvent.click(await screen.findByRole("button", { name: "bill_requests.resolve" }));

    expect(resolveServiceRequest).toHaveBeenCalledWith("REQ-1");
  });
});
