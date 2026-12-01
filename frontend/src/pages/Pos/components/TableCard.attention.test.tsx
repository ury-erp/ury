import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, cleanup } from "@testing-library/react";
import TableCard from "./TableCard";
import type { Table } from "../lib/table-api";

vi.mock("../i18n", () => ({
  t: (key: string, params?: any) => {
    if (key === "tables.attention_badge_label") return "Needs attention";
    if (key === "tables.attention_badge_tooltip")
      return `Occupied for ${params?.minutes} minutes or more — needs attention`;
    if (key === "tables.merged_with_list" && params)
      return `Merged: $${params.tables}`;
    return key;
  },
}));

vi.mock("./TableActionsMenu", () => ({
  default: () => <div data-testid="table-actions-menu">Menu</div>,
}));

vi.mock("./TableShapeIcon", () => ({
  TableShapeIcon: ({ shape }: { shape: string }) => (
    <div data-testid="table-shape">${shape}</div>
  ),
}));

vi.mock("@ury/core", () => ({
  formatInvoiceTime: (time: string) => time,
}));

const NOW_MS = new Date(2026, 11, 1, 12, 0, 0).getTime();
const MIN = 60_000;

const baseTable: Table = {
  name: "Table-01",
  restaurant_room: "Main Hall",
  occupied: 1,
  no_of_seats: 4,
  table_shape: "Rectangle",
  is_take_away: 0,
  latest_invoice_time: "11:15:00", // 45m before NOW_MS
} as any;

const baseProps = {
  menuOpen: false,
  onMenuOpenChange: () => {},
  onMerge: () => {},
  onUnmerge: () => {},
  onNavigate: () => {},
  onPreview: () => {},
  onPrint: () => {},
  isPrinting: false,
};

describe("TableCard — attention badge", () => {
  beforeEach(() => {
    cleanup();
  });

  it("shows the badge for occupied tables over or exactly at the threshold", () => {
    const { unmount } = render(
      <TableCard
        {...baseProps}
        table={baseTable}
        attentionThresholdMinutes={30}
        nowMs={NOW_MS}
      />
    );
    expect(screen.getByRole("img", { name: "Needs attention" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Needs attention" })).toHaveAttribute(
      "title",
      "Occupied for 30 minutes or more — needs attention"
    );
    unmount();

    render(
      <TableCard
        {...baseProps}
        table={{ ...baseTable, latest_invoice_time: "11:30:00" }} // exactly 30m
        attentionThresholdMinutes={30}
        nowMs={NOW_MS}
      />
    );
    expect(screen.getByRole("img", { name: "Needs attention" })).toBeInTheDocument();
  });

  it("hides the badge under the threshold, for free tables, and without a timestamp", () => {
    const { unmount } = render(
      <TableCard
        {...baseProps}
        table={{ ...baseTable, latest_invoice_time: "11:45:00" }} // 15m at NOW_MS
        attentionThresholdMinutes={30}
        nowMs={NOW_MS}
      />
    );
    expect(screen.queryByRole("img", { name: "Needs attention" })).toBeNull();
    unmount();

    const { unmount: unmount2 } = render(
      <TableCard
        {...baseProps}
        table={{ ...baseTable, occupied: 0 }}
        attentionThresholdMinutes={30}
        nowMs={NOW_MS}
      />
    );
    expect(screen.queryByRole("img", { name: "Needs attention" })).toBeNull();
    unmount2();

    render(
      <TableCard
        {...baseProps}
        table={{ ...baseTable, latest_invoice_time: null }}
        attentionThresholdMinutes={30}
        nowMs={NOW_MS}
      />
    );
    expect(screen.queryByRole("img", { name: "Needs attention" })).toBeNull();
  });

  it("hides the badge when the threshold config is zero or missing", () => {
    const { unmount } = render(
      <TableCard
        {...baseProps}
        table={baseTable}
        attentionThresholdMinutes={0}
        nowMs={NOW_MS}
      />
    );
    expect(screen.queryByRole("img", { name: "Needs attention" })).toBeNull();
    unmount();

    render(<TableCard {...baseProps} table={baseTable} nowMs={NOW_MS} />);
    expect(screen.queryByRole("img", { name: "Needs attention" })).toBeNull();
  });

  it("crosses the threshold on re-render as nowMs advances", () => {
    const { rerender } = render(
      <TableCard
        {...baseProps}
        table={{ ...baseTable, latest_invoice_time: "11:40:00" }} // 20m at NOW_MS
        attentionThresholdMinutes={30}
        nowMs={NOW_MS}
      />
    );
    expect(screen.queryByRole("img", { name: "Needs attention" })).toBeNull();

    rerender(
      <TableCard
        {...baseProps}
        table={{ ...baseTable, latest_invoice_time: "11:40:00" }} // 50m later
        attentionThresholdMinutes={30}
        nowMs={NOW_MS + 30 * MIN}
      />
    );
    expect(screen.getByRole("img", { name: "Needs attention" })).toBeInTheDocument();
  });

  it("follows occupied/free transitions on re-render", () => {
    const { rerender } = render(
      <TableCard
        {...baseProps}
        table={baseTable}
        attentionThresholdMinutes={30}
        nowMs={NOW_MS}
      />
    );
    expect(screen.getByRole("img", { name: "Needs attention" })).toBeInTheDocument();

    rerender(
      <TableCard
        {...baseProps}
        table={{ ...baseTable, occupied: 0 }}
        attentionThresholdMinutes={30}
        nowMs={NOW_MS}
      />
    );
    expect(screen.queryByRole("img", { name: "Needs attention" })).toBeNull();
  });

  it("anchors elapsed math to the serverTimeOffsetMs fallback when nowMs is omitted", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date(2026, 11, 1, 12, 0, 0));
    try {
      render(
        <TableCard
          {...baseProps}
          table={baseTable}
          attentionThresholdMinutes={30}
          serverTimeOffsetMs={0}
        />
      );
      expect(screen.getByRole("img", { name: "Needs attention" })).toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });
});
