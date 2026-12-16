import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi, beforeEach } from "vitest";
import Table from "./Table";

const subscribeTableOccupancyMock = vi.hoisted(() => vi.fn());

// Mock the API calls
const getRoomsMock = vi.fn();
const getTablesMock = vi.fn();
const getTableCountMock = vi.fn();
vi.mock("../lib/table-api", () => ({
  getRooms: (...args: any[]) => getRoomsMock(...args),
  getTables: (...args: any[]) => getTablesMock(...args),
  getTableCount: (...args: any[]) => getTableCountMock(...args),
  getVacantTablesForBranch: vi.fn().mockResolvedValue([]),
  mergeTablesBatch: vi.fn().mockResolvedValue(undefined),
  unmergeTables: vi.fn().mockResolvedValue(undefined),
  getActiveReservations: vi.fn().mockResolvedValue([]),
  checkTableReservation: vi.fn().mockResolvedValue(null),
  createTableReservation: vi.fn().mockResolvedValue({}),
  getBranchReservationSettings: vi.fn().mockResolvedValue({
    enable_reservation: 0,
    buffer_time: 30,
    grace_period: 15,
    avg_table_time_last_day: 0,
    avg_table_time_last_week: 0,
    calculated_duration: 90,
  }),
}));

// Mock table utilities
vi.mock("../lib/table-utils", () => ({
  getMergeGroupMembers: vi.fn(() => []),
  formatMergedTableLabelFromGroup: vi.fn(() => ""),
  getTableRenderGroups: (tables: any[]) => tables.map((t) => [t]),
  sortTablesByMergeGroups: (tables: any[]) => tables,
  formatReservationTime: vi.fn(() => ""),
  isReservationLockWindowActive: vi.fn(() => false),
  isTableDisabled: (table: any) => Number(table?.disabled) === 1,
  isOperationalTableVisible: (table: any) =>
    table.occupied === 1 || Number(table?.disabled) !== 1,
  filterOperationalTables: (tables: any[]) =>
    tables.filter(
      (table: any) => table.occupied === 1 || Number(table?.disabled) !== 1
    ),
}));

// Mock order API
vi.mock("../lib/order-api", () => ({
  getTableOrder: vi.fn().mockResolvedValue({ message: null }),
  captainTransfer: vi.fn().mockResolvedValue(undefined),
  tableTransfer: vi.fn().mockResolvedValue(undefined),
}));

// Mock print API
vi.mock("../lib/print", () => ({
  printOrder: vi.fn().mockResolvedValue(undefined),
}));

vi.mock("../lib/invoice-api", () => ({
  resolvePrintFormat: vi.fn(() => "Thermal"),
}));

// Mock stores
const mockPosStore = {
  posProfile: { name: "POS-001", branch: "Kozhikode", print_format: "Thermal" },
  setSelectedTable: vi.fn(),
  setSelectedOrderType: vi.fn(),
};

const mockRootStore = {
  user: { name: "user1", roles: [] },
};

vi.mock("../store/pos-store", () => ({
  usePOSStore: () => mockPosStore,
}));

vi.mock("../store/root-store", () => ({
  useRootStore: () => mockRootStore,
}));

// Mock react-router-dom
const navigateMock = vi.fn();
vi.mock("react-router-dom", () => ({
  useNavigate: () => navigateMock,
}));

// Mock core functions
vi.mock("@ury/core", async () => {
  const actual = await vi.importActual<typeof import("@ury/core")>("@ury/core");
  return {
    ...actual,
    formatCurrency: (amount: number) => `Rs. ${amount}`,
    canCaptainTransfer: vi.fn(() => false),
    canTableTransfer: vi.fn(() => true),
    isUserRestrictedFromTableOrders: vi.fn(() => false),
    subscribeTableOccupancy: (...args: unknown[]) => subscribeTableOccupancyMock(...args),
  };
});

// Mock UI components
vi.mock("@ury/ui", () => ({
  Spinner: () => <div data-testid="spinner">Loading...</div>,
  Button: ({ children, onClick, ...props }: any) => (
    <button onClick={onClick} {...props}>
      {children}
    </button>
  ),
  Badge: ({ children }: any) => <span data-testid="badge">{children}</span>,
  showToast: {
    success: vi.fn(),
    error: vi.fn(),
  },
  Card: ({ children }: any) => <div data-testid="card">{children}</div>,
  CardContent: ({ children }: any) => <div>{children}</div>,
}));

// Mock dialog components
vi.mock("../components/TableMergeDialog", () => ({
  default: () => <div data-testid="merge-dialog" />,
}));

vi.mock("../components/TableUnmergeDialog", () => ({
  default: () => <div data-testid="unmerge-dialog" />,
}));

vi.mock("../components/TableTransferDialog", () => ({
  default: () => <div data-testid="transfer-dialog" />,
}));

vi.mock("../components/CaptainTransferDialog", () => ({
  default: () => <div data-testid="captain-transfer-dialog" />,
}));

vi.mock("../components/TableCard", () => ({
  default: ({ table, onNavigate }: any) => (
    <div data-testid={`table-${table.name}`} onClick={onNavigate}>
      {table.name}
      <span>{table.occupied === 1 ? "Occupied" : "Available"}</span>
    </div>
  ),
  TABLE_STATE_STYLES: {},
}));

vi.mock("../components/LayoutView", () => ({
  default: () => <div data-testid="layout-view" />,
}));

vi.mock("../components/MergeLinkConnector", () => ({
  default: () => null,
}));

// Mock i18n
vi.mock("../i18n", () => ({
  t: (key: string) => key,
}));

// Mock data constants
vi.mock("../data/order-types", () => ({
  DINE_IN: "DINE_IN",
}));

describe("Table View", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    subscribeTableOccupancyMock.mockReturnValue(vi.fn());
    getRoomsMock.mockResolvedValue([
      { name: "Main Hall", branch: "Kozhikode" },
      { name: "VIP", branch: "Kozhikode" },
    ]);
    getTableCountMock.mockResolvedValue(5);
    getTablesMock.mockResolvedValue([
      { name: "T1", occupied: 0, restaurant_room: "Main Hall" },
      { name: "T2", occupied: 1, restaurant_room: "Main Hall" },
    ]);
  });

  it("renders the table view page", async () => {
    render(<Table />);

    await waitFor(() => {
      expect(screen.getByText("Main Hall")).toBeInTheDocument();
    });
  });

  it("shows loading spinner while fetching rooms", () => {
    getRoomsMock.mockImplementationOnce(() => new Promise(() => {})); // Never resolves

    render(<Table />);

    expect(screen.getAllByTestId("spinner").length).toBeGreaterThan(0);
  });

  it("displays rooms as tab buttons", async () => {
    render(<Table />);

    await waitFor(() => {
      expect(screen.getByText("Main Hall")).toBeInTheDocument();
      expect(screen.getByText("VIP")).toBeInTheDocument();
    });
  });

  it("displays room table count as badge", async () => {
    render(<Table />);

    await waitFor(() => {
      const badges = screen.getAllByTestId("badge");
      expect(badges.length).toBeGreaterThan(0);
    });
  });

  it("refreshes cached room counts from the API", async () => {
    sessionStorage.setItem(
      "ury_room_counts_Kozhikode",
      JSON.stringify({ "Main Hall": 7, VIP: 7 })
    );
    getTableCountMock.mockResolvedValue(9);

    render(<Table />);

    await waitFor(() => {
      expect(getTableCountMock).toHaveBeenCalledTimes(2);
    });
    expect(JSON.parse(sessionStorage.getItem("ury_room_counts_Kozhikode")!)).toEqual({
      "Main Hall": 9,
      VIP: 9,
    });
  });

  it("loads tables when a room is selected", async () => {
    render(<Table />);

    await waitFor(() => {
      expect(screen.getByTestId("table-T1")).toBeInTheDocument();
      expect(screen.getByTestId("table-T2")).toBeInTheDocument();
    });
  });

  it("shows loading spinner while fetching tables", async () => {
    getTablesMock.mockImplementationOnce(() => new Promise(() => {})); // Never resolves

    render(<Table />);

    await waitFor(() => {
      expect(screen.queryByTestId("spinner")).toBeInTheDocument();
    });
  });

  it("handles table navigation", async () => {
    const user = userEvent.setup();
    render(<Table />);

    await waitFor(() => {
      expect(screen.getByTestId("table-T1")).toBeInTheDocument();
    });

    await user.click(screen.getByTestId("table-T1"));

    expect(mockPosStore.setSelectedTable).toHaveBeenCalledWith("T1", "Main Hall");
    expect(mockPosStore.setSelectedOrderType).toHaveBeenCalled();
    expect(navigateMock).toHaveBeenCalledWith("/register");
  });

  it("displays layout view button", async () => {
    render(<Table />);

    await waitFor(() => {
      const layoutButton = screen.getByText(/layout_view/i);
      expect(layoutButton).toBeInTheDocument();
    });
  });

  it("shows merge dialog component", async () => {
    render(<Table />);

    await waitFor(() => {
      expect(screen.getByTestId("merge-dialog")).toBeInTheDocument();
    });
  });

  it("shows transfer dialog component", async () => {
    render(<Table />);

    await waitFor(() => {
      expect(screen.getByTestId("transfer-dialog")).toBeInTheDocument();
    });
  });

  it("uses the responsive table grid and merged legend styles", async () => {
    render(<Table />);

    await waitFor(() => {
      expect(screen.getByTestId("table-T1")).toBeInTheDocument();
    });

    const grid = screen.getByTestId("table-T1").parentElement;
    expect(grid).toHaveClass(
      "grid-cols-1",
      "gap-4",
      "pb-40",
      "sm:grid-cols-2",
      "lg:grid-cols-3",
      "xl:grid-cols-4",
      "2xl:grid-cols-5"
    );
    expect(grid?.parentElement).toHaveClass("max-w-screen-2xl");

    const mergedLegend = screen.getByText("tables.merged");
    expect(mergedLegend).toBeInTheDocument();
    expect(mergedLegend.previousElementSibling).toHaveClass("bg-primary-tint", "border-primary");

    const layoutAction = screen.getByText("tables.layout_view").parentElement;
    expect(layoutAction).toHaveClass("self-end", "sm:self-auto");
    expect(layoutAction?.parentElement).toHaveClass("flex-col", "sm:flex-row");
  });

  it("shows empty state when no tables found", async () => {
    getTablesMock.mockResolvedValueOnce([]);

    render(<Table />);

    await waitFor(() => {
      expect(screen.getByText(/tables.no_tables_found/i)).toBeInTheDocument();
    });
  });

  it("hides disabled free tables but keeps disabled occupied tables on the floor grid", async () => {
    getTablesMock.mockResolvedValue([
      { name: "T1", occupied: 0, restaurant_room: "Main Hall" },
      { name: "T2", occupied: 0, disabled: 1, restaurant_room: "Main Hall" },
      { name: "T3", occupied: 1, disabled: 1, restaurant_room: "Main Hall" },
    ]);

    render(<Table />);

    await waitFor(() => {
      expect(screen.getByTestId("table-T1")).toBeInTheDocument();
    });
    expect(screen.queryByTestId("table-T2")).not.toBeInTheDocument();
    // Disabled but occupied: the open order must stay reachable for settlement.
    expect(screen.getByTestId("table-T3")).toBeInTheDocument();
  });

  it("brings a re-enabled table back after refresh", async () => {
    const user = userEvent.setup();
    getTablesMock
      .mockResolvedValueOnce([
        { name: "T1", occupied: 0, disabled: 1, restaurant_room: "Main Hall" },
      ])
      .mockResolvedValueOnce([
        { name: "T1", occupied: 0, disabled: 0, restaurant_room: "Main Hall" },
      ]);

    render(<Table />);

    await waitFor(() => {
      expect(screen.queryByTestId("table-T1")).not.toBeInTheDocument();
    });

    // Re-selecting the current room forces a fresh load (useCache: false),
    // the same path the refresh buttons take.
    await user.click(screen.getByText("Main Hall"));

    await waitFor(() => {
      expect(screen.getByTestId("table-T1")).toBeInTheDocument();
    });
    expect(getTablesMock).toHaveBeenCalledTimes(2);
  });

  it("updates only the affected table and reconciles on realtime recovery", async () => {
    const unsubscribe = vi.fn();
    subscribeTableOccupancyMock.mockReturnValue(unsubscribe);
    const { unmount } = render(<Table />);

    await waitFor(() => {
      expect(screen.getByTestId("table-T1")).toBeInTheDocument();
    });
    const [handleUpdate, reconcile] = subscribeTableOccupancyMock.mock.calls[0];
    act(() => {
      handleUpdate({
        name: "T1",
        occupied: 1,
        latest_invoice_time: "11:32:10",
        restaurant_room: "Main Hall",
        branch: "Kozhikode",
        disabled: 0,
      });
    });

    expect(within(screen.getByTestId("table-T1")).getByText("Occupied")).toBeInTheDocument();
    expect(within(screen.getByTestId("table-T2")).getByText("Occupied")).toBeInTheDocument();

    const loadsBeforeReconnect = getTablesMock.mock.calls.length;
    act(() => reconcile());
    await waitFor(() => {
      expect(getTablesMock.mock.calls.length).toBeGreaterThan(loadsBeforeReconnect);
    });
    unmount();
    expect(unsubscribe).toHaveBeenCalledOnce();
  });
});
