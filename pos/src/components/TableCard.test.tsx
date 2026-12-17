import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import TableCard from "./TableCard";
import type { Table } from "../lib/table-api";

vi.mock("./TableShapeIcon", () => ({
  TableShapeIcon: ({ shape }: any) => <div data-testid="shape-icon">{shape}</div>,
}));

vi.mock("./TableActionsMenu", () => ({
  default: () => <div data-testid="actions-menu">Menu</div>,
}));

vi.mock("../i18n", () => ({
  t: (key: string, params?: any) => {
    if (params?.tables) return `Merged with ${params.tables}`;
    return key;
  },
}));

vi.mock("@ury/core", () => ({
  formatInvoiceTime: (time: string) => "10:00 AM",
}));

const mockTable: Table = {
  name: "Table-1",
  occupied: 0,
  no_of_seats: 4,
  restaurant_room: "Main Hall",
  latest_invoice_time: "2024-01-01 10:00:00",
  table_shape: "Rectangle",
  is_take_away: 0,
  branch: "Main Branch",
  company: "Test Company",
};

describe("TableCard", () => {
  it("renders table information", () => {
    render(
      <TableCard
        table={mockTable}
        menuOpen={false}
        onMenuOpenChange={() => {}}
        onMerge={() => {}}
        onUnmerge={() => {}}
        onNavigate={() => {}}
        onPreview={() => {}}
        onPrint={() => {}}
        isPrinting={false}
      />
    );

    expect(screen.getByText("Table-1")).toBeInTheDocument();
    expect(screen.getByText("Main Hall")).toBeInTheDocument();
    expect(screen.getByText("4")).toBeInTheDocument();
  });

  it("shows available badge for available table", () => {
    render(
      <TableCard
        table={mockTable}
        menuOpen={false}
        onMenuOpenChange={() => {}}
        onMerge={() => {}}
        onUnmerge={() => {}}
        onNavigate={() => {}}
        onPreview={() => {}}
        onPrint={() => {}}
        isPrinting={false}
      />
    );

    expect(screen.getByText(/tables.available/i)).toBeInTheDocument();
  });

  it("shows occupied badge for occupied table", () => {
    const occupiedTable = { ...mockTable, occupied: 1 };
    render(
      <TableCard
        table={occupiedTable}
        menuOpen={false}
        onMenuOpenChange={() => {}}
        onMerge={() => {}}
        onUnmerge={() => {}}
        onNavigate={() => {}}
        onPreview={() => {}}
        onPrint={() => {}}
        isPrinting={false}
      />
    );

    expect(screen.getByText(/tables.occupied/i)).toBeInTheDocument();
  });

  it("shows preview and print buttons for occupied table", () => {
    const occupiedTable = { ...mockTable, occupied: 1 };
    render(
      <TableCard
        table={occupiedTable}
        menuOpen={false}
        onMenuOpenChange={() => {}}
        onMerge={() => {}}
        onUnmerge={() => {}}
        onNavigate={() => {}}
        onPreview={() => {}}
        onPrint={() => {}}
        isPrinting={false}
      />
    );

    expect(screen.getByText("pos_ui.preview")).toBeInTheDocument();
    expect(screen.getByText("pos_ui.print")).toBeInTheDocument();
  });

  it("does not show preview and print buttons for available table", () => {
    render(
      <TableCard
        table={mockTable}
        menuOpen={false}
        onMenuOpenChange={() => {}}
        onMerge={() => {}}
        onUnmerge={() => {}}
        onNavigate={() => {}}
        onPreview={() => {}}
        onPrint={() => {}}
        isPrinting={false}
      />
    );

    expect(screen.queryByText("pos_ui.preview")).not.toBeInTheDocument();
    expect(screen.queryByText("pos_ui.print")).not.toBeInTheDocument();
  });

  it("calls onNavigate when available table is clicked", async () => {
    const handleNavigate = vi.fn();
    render(
      <TableCard
        table={mockTable}
        menuOpen={false}
        onMenuOpenChange={() => {}}
        onMerge={() => {}}
        onUnmerge={() => {}}
        onNavigate={handleNavigate}
        onPreview={() => {}}
        onPrint={() => {}}
        isPrinting={false}
      />
    );

    const cardElement = screen.getByRole("button");
    await userEvent.click(cardElement);

    expect(handleNavigate).toHaveBeenCalledTimes(1);
  });

  it("does not call onNavigate when occupied table is clicked", async () => {
    const handleNavigate = vi.fn();
    const occupiedTable = { ...mockTable, occupied: 1 };
    render(
      <TableCard
        table={occupiedTable}
        menuOpen={false}
        onMenuOpenChange={() => {}}
        onMerge={() => {}}
        onUnmerge={() => {}}
        onNavigate={handleNavigate}
        onPreview={() => {}}
        onPrint={() => {}}
        isPrinting={false}
      />
    );

    const cardElement = screen.getByRole("group");
    await userEvent.click(cardElement);

    expect(handleNavigate).not.toHaveBeenCalled();
  });

  it("renders merge group label when provided", () => {
    render(
      <TableCard
        table={mockTable}
        mergeGroupLabel="Table-1, Table-2"
        menuOpen={false}
        onMenuOpenChange={() => {}}
        onMerge={() => {}}
        onUnmerge={() => {}}
        onNavigate={() => {}}
        onPreview={() => {}}
        onPrint={() => {}}
        isPrinting={false}
      />
    );

    expect(screen.getByText(/Merged with Table-1, Table-2/i)).toBeInTheDocument();
  });

  it("shows printing state in print button", () => {
    const occupiedTable = { ...mockTable, occupied: 1 };
    render(
      <TableCard
        table={occupiedTable}
        menuOpen={false}
        onMenuOpenChange={() => {}}
        onMerge={() => {}}
        onUnmerge={() => {}}
        onNavigate={() => {}}
        onPreview={() => {}}
        onPrint={() => {}}
        isPrinting={true}
      />
    );

    expect(screen.getByText("pos_ui.printing")).toBeInTheDocument();
  });

  it("renders take away badge when applicable", () => {
    const takeAwayTable = { ...mockTable, is_take_away: 1 };
    render(
      <TableCard
        table={takeAwayTable}
        menuOpen={false}
        onMenuOpenChange={() => {}}
        onMerge={() => {}}
        onUnmerge={() => {}}
        onNavigate={() => {}}
        onPreview={() => {}}
        onPrint={() => {}}
        isPrinting={false}
      />
    );

    expect(screen.getByText("pos_ui.take_away")).toBeInTheDocument();
  });

  it("keeps long table names fully visible and wrapping, outside the status badge row", () => {
    const longNameTable = { ...mockTable, name: "Takeaway Counter 12", occupied: 1 };
    render(
      <TableCard
        table={longNameTable}
        menuOpen={false}
        onMenuOpenChange={() => {}}
        onMerge={() => {}}
        onUnmerge={() => {}}
        onNavigate={() => {}}
        onPreview={() => {}}
        onPrint={() => {}}
        isPrinting={false}
      />
    );

    const nameElement = screen.getByText("Takeaway Counter 12");
    expect(nameElement).toBeInTheDocument();
    expect(nameElement).toHaveClass("break-words");
    expect(nameElement).not.toHaveClass("truncate");
    expect(nameElement).not.toHaveClass("shrink-0");

    const headerRow = nameElement.parentElement!.parentElement!;
    expect(headerRow.contains(screen.getByText("tables.occupied"))).toBe(false);
  });

  it("right-aligns the room value", () => {
    render(
      <TableCard
        table={mockTable}
        menuOpen={false}
        onMenuOpenChange={() => {}}
        onMerge={() => {}}
        onUnmerge={() => {}}
        onNavigate={() => {}}
        onPreview={() => {}}
        onPrint={() => {}}
        isPrinting={false}
      />
    );

    expect(screen.getByText("Main Hall")).toHaveClass("md:text-end", "break-words");
  });
});
