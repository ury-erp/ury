import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import TableSelectionDialog from "./TableSelectionDialog";

const getRoomsMock = vi.fn();
const getTablesMock = vi.fn();
const getActiveReservationsMock = vi.fn();
const checkTableReservationMock = vi.fn();
const getTableOrderMock = vi.fn();
vi.mock("../lib/table-api", () => ({
  getRooms: (...args: any[]) => getRoomsMock(...args),
  getTables: (...args: any[]) => getTablesMock(...args),
  getActiveReservations: (...args: any[]) => getActiveReservationsMock(...args),
  checkTableReservation: (...args: any[]) => checkTableReservationMock(...args),
}));

vi.mock("../lib/order-api", () => ({
  getTableOrder: (...args: any[]) => getTableOrderMock(...args),
}));

vi.mock("../store/pos-store", () => ({
  usePOSStore: () => ({
    selectedTable: null,
    setSelectedTable: vi.fn(),
    posProfile: {
      name: "POS-1",
      branch: "Main Branch",
    },
  }),
}));

vi.mock("../lib/table-utils", () => ({
  getMergeGroupMembers: () => [],
  formatMergedTableLabelFromGroup: () => null,
  formatReservationTime: () => '',
  isReservationLockWindowActive: () => false,
  isTableDisabled: (table: any) => Number(table?.disabled) === 1,
  isOperationalTableVisible: (table: any) =>
    table.occupied === 1 || Number(table?.disabled) !== 1,
  filterOperationalTables: (tables: any[]) =>
    tables.filter(
      (table: any) => table.occupied === 1 || Number(table?.disabled) !== 1
    ),
}));

vi.mock("../i18n", () => ({
  t: (key: string) => key,
}));

vi.mock("./TableShapeIcon", () => ({
  TableShapeIcon: () => <div>Table Icon</div>,
}));

describe("TableSelectionDialog", () => {
  const mockRooms = [
    { name: "Room-1", branch: "Main Branch" },
    { name: "Room-2", branch: "Main Branch" },
  ];

  const mockTables = [
    { name: "Table-1", occupied: 0, table_shape: "Rectangle", no_of_seats: 4, layout_x: 100, layout_y: 100 },
    { name: "Table-2", occupied: 1, table_shape: "Circle", no_of_seats: 2, layout_x: 200, layout_y: 100 },
    { name: "Table-3", occupied: 0, table_shape: "Square", no_of_seats: 6, layout_x: 300, layout_y: 100 },
  ];

  beforeEach(() => {
    // resetAllMocks (not clearAllMocks) is required here: clearAllMocks only
    // wipes call history, not queued mockImplementationOnce overrides -- a
    // leftover queued override from an earlier test in this file (if the
    // component ends up calling the mock fewer times than expected) can
    // silently apply to a later, unrelated test instead of that test's own
    // override, which is exactly what made "shows loading spinner while
    // fetching tables" flaky in a test-order-dependent way.
    vi.resetAllMocks();
    getRoomsMock.mockResolvedValue(mockRooms);
    getTablesMock.mockResolvedValue(mockTables);
    getActiveReservationsMock.mockResolvedValue([]);
    checkTableReservationMock.mockResolvedValue(null);
    getTableOrderMock.mockResolvedValue({ message: null });
    localStorage.clear();
    sessionStorage.clear();
  });

  it("renders dialog title", async () => {
    render(<TableSelectionDialog onClose={vi.fn()} />);

    await waitFor(() => {
      expect(screen.getByText("common.select_table_title")).toBeInTheDocument();
    });
  });

  it("loads and displays rooms on mount", async () => {
    render(<TableSelectionDialog onClose={vi.fn()} />);

    await waitFor(() => {
      expect(screen.getByText("Room-1")).toBeInTheDocument();
      expect(screen.getByText("Room-2")).toBeInTheDocument();
    });
  });

  it("loads tables when a room is selected", async () => {
    render(<TableSelectionDialog onClose={vi.fn()} />);

    await waitFor(() => {
      expect(screen.getByText("Room-1")).toBeInTheDocument();
    });

    expect(getTablesMock).toHaveBeenCalled();
  });

  it("displays tables in a grid", async () => {
    render(<TableSelectionDialog onClose={vi.fn()} />);

    await waitFor(() => {
      expect(screen.getByText("Table-1")).toBeInTheDocument();
      expect(screen.getByText("Table-2")).toBeInTheDocument();
      expect(screen.getByText("Table-3")).toBeInTheDocument();
    });
  });

  it("shows occupied badge for occupied tables", async () => {
    render(<TableSelectionDialog onClose={vi.fn()} />);

    await waitFor(() => {
      expect(screen.getByText("Table-2")).toBeInTheDocument();
    });

    const badges = screen.getAllByText("tables.occupied");
    expect(badges.length).toBeGreaterThan(0);
  });

  it("shows loading spinner while fetching rooms", async () => {
    getRoomsMock.mockImplementationOnce(() => new Promise(resolve => setTimeout(() => resolve(mockRooms), 100)));
    
    render(<TableSelectionDialog onClose={vi.fn()} />);

    expect(screen.getByText("common.loading_rooms")).toBeInTheDocument();
  });

  it("shows loading spinner while fetching tables", async () => {
    // This test only cares about the loading state, not what happens once
    // tables actually arrive -- a promise that never resolves makes that
    // state deterministic instead of racing a timer against however long
    // "wait for rooms to render" happens to take on a given machine (a fixed
    // millisecond delay was flaky under CI timing jitter even at 1000ms).
    getTablesMock.mockImplementationOnce(() => new Promise(() => {}));

    render(<TableSelectionDialog onClose={vi.fn()} />);

    // findByText retries until the loading state commits; waiting on
    // "Room-1" and then asserting synchronously raced the passive effect that
    // sets loadingTables.
    expect(await screen.findByText("common.loading_tables")).toBeInTheDocument();
  });

  it("shows error message when room loading fails", async () => {
    getRoomsMock.mockRejectedValueOnce(new Error("Failed to load"));
    
    render(<TableSelectionDialog onClose={vi.fn()} />);

    await waitFor(() => {
      const errorMessages = screen.queryAllByText("errors.failed_load_rooms");
      if (errorMessages.length === 0) {
        expect(screen.getByText("Failed to load rooms")).toBeInTheDocument();
      } else {
        expect(errorMessages.length).toBeGreaterThan(0);
      }
    });
  });

  it("shows error message when table loading fails", async () => {
    getTablesMock.mockRejectedValueOnce(new Error("Failed to load"));
    
    render(<TableSelectionDialog onClose={vi.fn()} />);

    await waitFor(() => {
      const errorMessages = screen.queryAllByText("errors.failed_load_tables");
      if (errorMessages.length === 0) {
        expect(screen.getByText("Failed to load tables")).toBeInTheDocument();
      } else {
        expect(errorMessages.length).toBeGreaterThan(0);
      }
    });
  });

  it("caches rooms in session storage", async () => {
    render(<TableSelectionDialog onClose={vi.fn()} />);

    await waitFor(() => {
      expect(screen.getByText("Room-1")).toBeInTheDocument();
    });

    const cached = sessionStorage.getItem("ury_rooms_Main Branch");
    expect(cached).toBeTruthy();
  });

  it("refreshes rooms instead of using a stale cached disabled room", async () => {
    sessionStorage.setItem(
      "ury_rooms_Main Branch",
      JSON.stringify([{ name: "Disabled Room", branch: "Main Branch", disabled: 1 }])
    );
    getRoomsMock.mockResolvedValue([mockRooms[0]]);

    render(<TableSelectionDialog onClose={vi.fn()} />);

    expect(await screen.findByText("Room-1")).toBeInTheDocument();
    expect(screen.queryByText("Disabled Room")).not.toBeInTheDocument();
    expect(getRoomsMock).toHaveBeenCalled();
    expect(JSON.parse(sessionStorage.getItem("ury_rooms_Main Branch")!)).toEqual([mockRooms[0]]);
  });

  it("calls onClose when close button is clicked", async () => {
    const onClose = vi.fn();
    render(<TableSelectionDialog onClose={onClose} />);

    await waitFor(() => {
      expect(screen.getByText("Room-1")).toBeInTheDocument();
    });

    const buttons = screen.getAllByRole("button");
    if (buttons.length > 0) {
      await userEvent.click(buttons[0]);
      expect(onClose).toHaveBeenCalled();
    }
  });

  it("caches tables per room", async () => {
    render(<TableSelectionDialog onClose={vi.fn()} />);

    await waitFor(() => {
      expect(screen.getByText("Room-1")).toBeInTheDocument();
    });

    const callCount = getTablesMock.mock.calls.length;

    const room1Button = screen.getByText("Room-1");
    await userEvent.click(room1Button);

    expect(getTablesMock.mock.calls.length).toBe(callCount);
  });

  // Asserts that the rendered table cards appear in exactly this order,
  // regardless of the order the API returned them in.
  const expectTableDomOrder = async (...names: string[]) => {
    await waitFor(() => {
      const elements = names.map((name) => screen.getByText(name));
      for (let i = 0; i + 1 < elements.length; i += 1) {
        expect(
          elements[i].compareDocumentPosition(elements[i + 1]) & Node.DOCUMENT_POSITION_FOLLOWING
        ).toBeTruthy();
      }
    });
  };

  it("displays tables in natural name order (T1 < T2 < T10, Takeaway1 < Takeaway2 < Takeaway10)", async () => {
    getTablesMock.mockResolvedValue([
      { name: "T10", occupied: 0, table_shape: "Rectangle", no_of_seats: 4, layout_x: 300, layout_y: 100 },
      { name: "T2", occupied: 0, table_shape: "Circle", no_of_seats: 2, layout_x: 200, layout_y: 100 },
      { name: "Takeaway10", occupied: 0, table_shape: "Square", no_of_seats: 2, layout_x: 400, layout_y: 100 },
      { name: "T1", occupied: 0, table_shape: "Square", no_of_seats: 6, layout_x: 100, layout_y: 100 },
      { name: "Takeaway2", occupied: 0, table_shape: "Rectangle", no_of_seats: 4, layout_x: 500, layout_y: 100 },
      { name: "Takeaway1", occupied: 0, table_shape: "Circle", no_of_seats: 2, layout_x: 600, layout_y: 100 },
    ]);
    render(<TableSelectionDialog onClose={vi.fn()} />);

    await expectTableDomOrder("T1", "T2", "T10", "Takeaway1", "Takeaway2", "Takeaway10");
  });

  it("uses natural order for multi-number names and ignores case", async () => {
    getTablesMock.mockResolvedValue([
      { name: "A1B10", occupied: 0, table_shape: "Rectangle", no_of_seats: 4, layout_x: 100, layout_y: 100 },
      { name: "T10", occupied: 0, table_shape: "Circle", no_of_seats: 2, layout_x: 200, layout_y: 100 },
      { name: "A1B2", occupied: 0, table_shape: "Square", no_of_seats: 6, layout_x: 300, layout_y: 100 },
      { name: "t2", occupied: 0, table_shape: "Square", no_of_seats: 2, layout_x: 400, layout_y: 100 },
    ]);
    render(<TableSelectionDialog onClose={vi.fn()} />);

    await expectTableDomOrder("A1B2", "A1B10", "t2", "T10");
  });

  it("never offers disabled free tables for new orders", async () => {
    getTablesMock.mockResolvedValue([
      { name: "Table-1", occupied: 0, table_shape: "Rectangle", no_of_seats: 4, layout_x: 100, layout_y: 100 },
      { name: "Table-2", occupied: 0, disabled: 1, table_shape: "Circle", no_of_seats: 2, layout_x: 200, layout_y: 100 },
    ]);
    render(<TableSelectionDialog onClose={vi.fn()} />);

    await waitFor(() => {
      expect(screen.getByText("Table-1")).toBeInTheDocument();
    });
    expect(screen.queryByText("Table-2")).not.toBeInTheDocument();
  });

  it("keeps disabled occupied tables selectable so existing orders stay reachable", async () => {
    getTablesMock.mockResolvedValue([
      { name: "Table-1", occupied: 0, table_shape: "Rectangle", no_of_seats: 4, layout_x: 100, layout_y: 100 },
      { name: "Table-2", occupied: 1, disabled: 1, table_shape: "Circle", no_of_seats: 2, layout_x: 200, layout_y: 100 },
    ]);
    render(<TableSelectionDialog onClose={vi.fn()} />);

    await waitFor(() => {
      expect(screen.getByText("Table-2")).toBeInTheDocument();
    });
    expect(screen.getAllByText("tables.occupied").length).toBeGreaterThan(0);
  });
});
