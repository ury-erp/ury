import { render, screen, cleanup } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import CaptainTableCard from "./CaptainTableCard";
import type { Table } from "../../lib/table-api";
import type { ActiveTableOrder } from "../lib/captain-table-api";

vi.mock("@ury/core", () => ({
  formatCurrency: (amount: number) => `Rs. ${amount}`,
}));

vi.mock("@ury/ui", () => ({
  cn: (...args: any[]) => args.filter(Boolean).join(" "),
  Badge: ({ children, variant }: any) => (
    <span data-badge-variant={variant}>{children}</span>
  ),
}));

const mockTable: Table = {
  name: "Table 5",
  occupied: 0,
  latest_invoice_time: null,
  no_of_seats: 4,
};

const NOW_MS = new Date(2026, 11, 1, 12, 0, 0).getTime();
const MIN = 60_000;

const staleOccupiedTable: Table = {
  ...mockTable,
  occupied: 1,
  latest_invoice_time: "11:15:00", // 45m before NOW_MS
};

describe("CaptainTableCard", () => {
  beforeEach(() => {
    cleanup();
  });

  it("renders a free table card", () => {
    render(
      <CaptainTableCard
        table={mockTable}
        ownership="free"
        onTap={vi.fn()}
      />
    );

    expect(screen.getByText(/Table 5/)).toBeInTheDocument();
    expect(screen.getByText(/Free/)).toBeInTheDocument();
  });

  it("renders a mine table card", () => {
    render(
      <CaptainTableCard
        table={mockTable}
        ownership="mine"
        onTap={vi.fn()}
      />
    );

    expect(screen.getByText(/Table 5/)).toBeInTheDocument();
    expect(screen.getByText(/Mine/)).toBeInTheDocument();
  });

  it("renders owner name for other captain's table", () => {
    const order: ActiveTableOrder = {
      waiter: "user123",
      grandTotal: 500,
      invoicePrinted: false,
    };

    render(
      <CaptainTableCard
        table={mockTable}
        ownership="other"
        ownerName="John Doe"
        order={order}
        onTap={vi.fn()}
      />
    );

    expect(screen.getByText(/John Doe/)).toBeInTheDocument();
  });

  it("shows billed/locked state with icon", () => {
    const order: ActiveTableOrder = {
      waiter: "user123",
      grandTotal: 500,
      invoicePrinted: true,
    };

    render(
      <CaptainTableCard
        table={{ ...mockTable, occupied: 1 }}
        order={order}
        ownership="other"
        onTap={vi.fn()}
      />
    );

    expect(screen.getByText(/Billed/)).toBeInTheDocument();
  });

  it("displays merge partners when present", () => {
    render(
      <CaptainTableCard
        table={mockTable}
        ownership="free"
        mergePartners={["Table 6", "Table 7"]}
        onTap={vi.fn()}
      />
    );

    expect(screen.getByText(/Table 6, Table 7/)).toBeInTheDocument();
  });

  it("displays grand total when order is present", () => {
    const order: ActiveTableOrder = {
      waiter: "user123",
      grandTotal: 500,
      invoicePrinted: false,
    };

    render(
      <CaptainTableCard
        table={{ ...mockTable, occupied: 1 }}
        order={order}
        ownership="mine"
        onTap={vi.fn()}
      />
    );

    expect(screen.getByText(/Rs. 500/)).toBeInTheDocument();
  });

  it("displays number of seats", () => {
    render(
      <CaptainTableCard
        table={mockTable}
        ownership="free"
        onTap={vi.fn()}
      />
    );

    expect(screen.getByText(/4/)).toBeInTheDocument();
  });

  it("shows elapsed time for occupied table", () => {
    // latest_invoice_time is a Frappe Time field -- a bare "HH:MM:SS" string
    // with no date component (see the minutesElapsed() comment in
    // CaptainTableCard.tsx) -- not a full ISO datetime.
    const pastDate = new Date(Date.now() - 60000);
    const pastTime = pastDate.toTimeString().slice(0, 8);
    render(
      <CaptainTableCard
        table={{
          ...mockTable,
          occupied: 1,
          latest_invoice_time: pastTime,
        }}
        ownership="mine"
        onTap={vi.fn()}
      />
    );

    // Should show "1m" or similar
    expect(screen.getByText(/m/)).toBeInTheDocument();
  });

  it("calls onTap when card is clicked", async () => {
    const onTap = vi.fn();
    const user = userEvent.setup();

    render(
      <CaptainTableCard
        table={mockTable}
        ownership="free"
        onTap={onTap}
      />
    );

    const button = screen.getByRole("button");
    await user.click(button);

    expect(onTap).toHaveBeenCalled();
  });

  it("displays different colors for different ownership states", () => {
    const { rerender } = render(
      <CaptainTableCard
        table={mockTable}
        ownership="free"
        onTap={vi.fn()}
      />
    );

    // Check free state renders
    expect(screen.getByText(/Free/)).toBeInTheDocument();

    rerender(
      <CaptainTableCard
        table={mockTable}
        ownership="mine"
        onTap={vi.fn()}
      />
    );

    expect(screen.getByText(/Mine/)).toBeInTheDocument();
  });

  it("does not show owner name when ownership is mine", () => {
    render(
      <CaptainTableCard
        table={mockTable}
        ownership="mine"
        ownerName="John Doe"
        onTap={vi.fn()}
      />
    );

    // Owner name should not appear when it's the current user's table
    const ownerText = screen.queryByText(/John Doe/);
    expect(ownerText).not.toBeInTheDocument();
  });
});

describe("CaptainTableCard — attention badge", () => {
  beforeEach(() => {
    cleanup();
  });

  it("shows a red circular ! badge for occupied tables past the threshold", () => {
    render(
      <CaptainTableCard
        table={staleOccupiedTable}
        ownership="other"
        attentionThresholdMinutes={30}
        nowMs={NOW_MS}
        onTap={vi.fn()}
      />
    );

    const badge = screen.getByRole("img", {
      name: "Needs attention — open 45m",
    });
    expect(badge).toHaveTextContent("!");
    expect(badge).toHaveAttribute("title", "Needs attention — open 45m");
    expect(badge.className).toContain("rounded-full");
    expect(badge.className).toContain("bg-red-500");
  });

  it("flags occupied tables at exactly the threshold", () => {
    render(
      <CaptainTableCard
        table={{ ...staleOccupiedTable, latest_invoice_time: "11:30:00" }} // exactly 30m
        ownership="mine"
        attentionThresholdMinutes={30}
        nowMs={NOW_MS}
        onTap={vi.fn()}
      />
    );

    expect(
      screen.getByRole("img", { name: "Needs attention — open 30m" })
    ).toBeInTheDocument();
  });

  it("hides the badge under the threshold, for free tables, and without a timestamp", () => {
    const { unmount } = render(
      <CaptainTableCard
        table={{ ...staleOccupiedTable, latest_invoice_time: "11:45:00" }} // 15m at NOW_MS
        ownership="other"
        attentionThresholdMinutes={30}
        nowMs={NOW_MS}
        onTap={vi.fn()}
      />
    );
    expect(screen.queryByRole("img", { name: /Needs attention/ })).toBeNull();
    unmount();

    const { unmount: unmount2 } = render(
      <CaptainTableCard
        table={{ ...mockTable, latest_invoice_time: "08:00:00" }}
        ownership="free"
        attentionThresholdMinutes={30}
        nowMs={NOW_MS}
        onTap={vi.fn()}
      />
    );
    expect(screen.queryByRole("img", { name: /Needs attention/ })).toBeNull();
    unmount2();

    render(
      <CaptainTableCard
        table={{ ...staleOccupiedTable, latest_invoice_time: null }}
        ownership="other"
        attentionThresholdMinutes={30}
        nowMs={NOW_MS}
        onTap={vi.fn()}
      />
    );
    expect(screen.queryByRole("img", { name: /Needs attention/ })).toBeNull();
  });

  it("hides the badge when the threshold is unset or non-positive", () => {
    const { unmount } = render(
      <CaptainTableCard
        table={staleOccupiedTable}
        ownership="other"
        attentionThresholdMinutes={null}
        nowMs={NOW_MS}
        onTap={vi.fn()}
      />
    );
    expect(screen.queryByRole("img", { name: /Needs attention/ })).toBeNull();
    unmount();

    const { unmount: unmount2 } = render(
      <CaptainTableCard
        table={staleOccupiedTable}
        ownership="other"
        attentionThresholdMinutes={0}
        nowMs={NOW_MS}
        onTap={vi.fn()}
      />
    );
    expect(screen.queryByRole("img", { name: /Needs attention/ })).toBeNull();
    unmount2();

    render(
      <CaptainTableCard
        table={staleOccupiedTable}
        ownership="other"
        nowMs={NOW_MS}
        onTap={vi.fn()}
      />
    );
    expect(screen.queryByRole("img", { name: /Needs attention/ })).toBeNull();
  });

  it("still flags billed-but-occupied tables (no billed exclusion)", () => {
    render(
      <CaptainTableCard
        table={staleOccupiedTable}
        order={{ waiter: "user123", grandTotal: 500, invoicePrinted: true, invoiceName: "INV-001" }}
        ownership="other"
        attentionThresholdMinutes={30}
        nowMs={NOW_MS}
        onTap={vi.fn()}
      />
    );

    // The billed lock icon stays, and the attention badge shows too — a
    // billed-but-still-occupied table still needs clearing.
    expect(screen.getByLabelText("Billed / locked")).toBeInTheDocument();
    expect(
      screen.getByRole("img", { name: "Needs attention — open 45m" })
    ).toBeInTheDocument();
  });

  it("crosses the threshold on re-render as nowMs advances", () => {
    const { rerender } = render(
      <CaptainTableCard
        table={{ ...staleOccupiedTable, latest_invoice_time: "11:40:00" }} // 20m at NOW_MS
        ownership="other"
        attentionThresholdMinutes={30}
        nowMs={NOW_MS}
        onTap={vi.fn()}
      />
    );
    expect(screen.queryByRole("img", { name: /Needs attention/ })).toBeNull();

    rerender(
      <CaptainTableCard
        table={{ ...staleOccupiedTable, latest_invoice_time: "11:40:00" }} // 50m later
        ownership="other"
        attentionThresholdMinutes={30}
        nowMs={NOW_MS + 30 * MIN}
        onTap={vi.fn()}
      />
    );
    expect(
      screen.getByRole("img", { name: /Needs attention/ })
    ).toBeInTheDocument();
  });

  it("follows occupied/free transitions on re-render", () => {
    const { rerender } = render(
      <CaptainTableCard
        table={staleOccupiedTable}
        ownership="other"
        attentionThresholdMinutes={30}
        nowMs={NOW_MS}
        onTap={vi.fn()}
      />
    );
    expect(screen.getByRole("img", { name: /Needs attention/ })).toBeInTheDocument();

    rerender(
      <CaptainTableCard
        table={{ ...staleOccupiedTable, occupied: 0 }}
        ownership="free"
        attentionThresholdMinutes={30}
        nowMs={NOW_MS}
        onTap={vi.fn()}
      />
    );
    expect(screen.queryByRole("img", { name: /Needs attention/ })).toBeNull();
  });
});
