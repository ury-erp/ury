import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { BrowserRouter } from "react-router-dom";
import CaptainTables from "./CaptainTables";
import { ATTENTION_REFRESH_INTERVAL_MS } from "../../lib/table-attention";
import { call } from "@ury/core";

const mockUseCaptainContext = vi.fn();
const mockGetRooms = vi.fn();
const mockGetTables = vi.fn();
const mockGetActiveTableOrders = vi.fn();
const mockGetUserFullNames = vi.fn();

const mockPosStore = {
  posProfile: {
    name: "POS-001",
    branch: "Kozhikode",
    tableAttention: 30,
  },
};

vi.mock("../hooks/useCaptainContext", () => ({
  useCaptainContext: () => mockUseCaptainContext(),
}));

vi.mock("../../lib/table-api", () => ({
  getRooms: (...args: any[]) => mockGetRooms(...args),
  getTables: (...args: any[]) => mockGetTables(...args),
}));

vi.mock("../lib/captain-table-api", () => ({
  getActiveTableOrders: (...args: any[]) => mockGetActiveTableOrders(...args),
  getUserFullNames: (...args: any[]) => mockGetUserFullNames(...args),
}));

vi.mock("../../store/pos-store", () => ({
  usePOSStore: () => mockPosStore,
}));

vi.mock("../../components/TableActionsMenu", () => ({
  default: () => <div data-testid="table-actions-menu">Menu</div>,
}));

vi.mock("../../components/TableMergeDialog", () => ({
  default: () => <div data-testid="merge-dialog" />,
}));

vi.mock("../../components/TableUnmergeDialog", () => ({
  default: () => <div data-testid="unmerge-dialog" />,
}));

vi.mock("@ury/ui", () => ({
  Button: ({ children, ...props }: any) => <button {...props}>{children}</button>,
  Spinner: ({ message }: { message: string }) => (
    <div data-testid="spinner">{message}</div>
  ),
  Badge: ({ children, ...props }: any) => <span {...props}>{children}</span>,
  cn: (...args: any[]) => args.filter(Boolean).join(" "),
  showToast: {
    error: vi.fn(),
    success: vi.fn(),
  },
}));

vi.mock("@ury/core", () => ({
  formatCurrency: (amount: number) => `Rs. ${amount}`,
  subscribeTableOccupancy: vi.fn(() => vi.fn()),
  naturalCompare: (a: string, b: string) =>
    String(a).localeCompare(String(b), undefined, { numeric: true }),
  call: { get: vi.fn() },
}));

vi.mock("react-router-dom", async () => {
  const actual = await vi.importActual("react-router-dom");
  return {
    ...actual,
    useNavigate: () => vi.fn(),
  };
});

const MIN = 60_000;

/** Bare "HH:MM:SS" Frappe Time string for `minutes` minutes before the mocked clock. */
function minutesAgo(minutes: number): string {
  const d = new Date(Date.now() - minutes * MIN);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

/** Local ISO string (no microseconds), matching get_server_time's payload shape. */
function serverIsoNow(): string {
  const d = new Date();
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

function table(overrides: Record<string, unknown>) {
  return {
    occupied: 0,
    latest_invoice_time: null,
    no_of_seats: 4,
    ...overrides,
  };
}

async function flushAsync() {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(0);
  });
}

async function renderCaptainTables() {
  await act(async () => {
    render(
      <BrowserRouter>
        <CaptainTables />
      </BrowserRouter>
    );
  });
  // Context already mocked as loaded; rooms fetch -> room default -> tables
  // and active orders fetch in parallel: flush chained async stages.
  await flushAsync();
  await flushAsync();
  await flushAsync();
}

describe("CaptainTables — attention badge and automatic updates", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date(2026, 11, 1, 12, 0, 0));
    vi.clearAllMocks();
    vi.mocked(call.get).mockImplementation(() =>
      Promise.resolve({ message: serverIsoNow() })
    );
    mockUseCaptainContext.mockReturnValue({
      context: { user: "user123" },
      capabilities: { canAccessOtherCaptainsTables: false },
      branch: "Kozhikode",
      rooms: [{ name: "Main Hall" }],
      isLoading: false,
      error: null,
    });
    mockGetRooms.mockResolvedValue([{ name: "Main Hall", branch: "Kozhikode" }]);
    mockGetActiveTableOrders.mockResolvedValue(new Map());
    mockGetUserFullNames.mockResolvedValue(new Map());
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("shows the red ! badge on occupied tables past the threshold only", async () => {
    mockGetTables.mockResolvedValue([
      table({ name: "T-stale", occupied: 1, latest_invoice_time: minutesAgo(45) }),
      table({ name: "T-fresh", occupied: 1, latest_invoice_time: minutesAgo(10) }),
      table({ name: "T-free", occupied: 0, latest_invoice_time: minutesAgo(120) }),
    ]);

    await renderCaptainTables();

    expect(
      screen.getByRole("img", { name: "Needs attention — open 45m" })
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("img", { name: "Needs attention — open 10m" })
    ).toBeNull();
    expect(
      screen.queryByRole("img", { name: "Needs attention — open 2h" })
    ).toBeNull();
  });

  it("lights up automatically when the threshold is crossed between refreshes", async () => {
    mockGetTables.mockResolvedValue([
      table({ name: "T-cross", occupied: 1, latest_invoice_time: minutesAgo(29) }),
    ]);

    await renderCaptainTables();
    expect(screen.queryByRole("img", { name: /Needs attention/ })).toBeNull();

    await act(async () => {
      // Advancing the fake timers moves the system clock with them: 31 min
      // elapsed by the first 30-second tick, no user interaction needed.
      await vi.advanceTimersByTimeAsync(2 * MIN);
    });

    expect(
      screen.getByRole("img", { name: "Needs attention — open 31m" })
    ).toBeInTheDocument();
  });

  it("refreshes elapsed time immediately when the tab becomes visible again", async () => {
    mockGetTables.mockResolvedValue([
      table({ name: "T-cross", occupied: 1, latest_invoice_time: minutesAgo(29) }),
    ]);

    await renderCaptainTables();
    expect(screen.queryByRole("img", { name: /Needs attention/ })).toBeNull();

    Object.defineProperty(document, "visibilityState", {
      value: "hidden",
      configurable: true,
    });
    await act(async () => {
      vi.setSystemTime(new Date(2026, 11, 1, 12, 2, 0)); // 31 min elapsed now
      document.dispatchEvent(new Event("visibilitychange"));
    });
    expect(screen.queryByRole("img", { name: /Needs attention/ })).toBeNull();

    Object.defineProperty(document, "visibilityState", {
      value: "visible",
      configurable: true,
    });
    await act(async () => {
      document.dispatchEvent(new Event("visibilitychange"));
    });
    expect(
      screen.getByRole("img", { name: "Needs attention — open 31m" })
    ).toBeInTheDocument();

    Object.defineProperty(document, "visibilityState", {
      value: "visible",
      configurable: true,
    });
  });

  it("fetches the server-time offset exactly once across ticks", async () => {
    mockGetTables.mockResolvedValue([
      table({ name: "T-stale", occupied: 1, latest_invoice_time: minutesAgo(45) }),
    ]);

    await renderCaptainTables();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(ATTENTION_REFRESH_INTERVAL_MS * 3);
    });

    expect(vi.mocked(call.get)).toHaveBeenCalledTimes(1);
    expect(vi.mocked(call.get).mock.calls[0][0]).toBe(
      "ury.ury.api.ury_server_time.get_server_time"
    );
  });

  it("still flags billed-but-occupied tables past the threshold", async () => {
    mockGetTables.mockResolvedValue([
      table({ name: "T-billed", occupied: 1, latest_invoice_time: minutesAgo(45) }),
    ]);
    mockGetActiveTableOrders.mockResolvedValue(
      new Map([
        [
          "T-billed",
          { waiter: "user123", grandTotal: 500, invoicePrinted: true },
        ],
      ])
    );

    await renderCaptainTables();

    expect(screen.getByLabelText("Billed / locked")).toBeInTheDocument();
    expect(
      screen.getByRole("img", { name: "Needs attention — open 45m" })
    ).toBeInTheDocument();
  });

  it("shows no badges when the profile threshold is zero or missing", async () => {
    mockGetTables.mockResolvedValue([
      table({ name: "T-stale", occupied: 1, latest_invoice_time: minutesAgo(45) }),
    ]);

    mockPosStore.posProfile.tableAttention = 0;
    await renderCaptainTables();
    await flushAsync();
    expect(screen.getByText("T-stale")).toBeInTheDocument();
    expect(screen.queryByRole("img", { name: /Needs attention/ })).toBeNull();

    cleanup();
    vi.clearAllMocks();
    vi.mocked(call.get).mockImplementation(() =>
      Promise.resolve({ message: serverIsoNow() })
    );
    mockGetRooms.mockResolvedValue([{ name: "Main Hall", branch: "Kozhikode" }]);
    mockGetTables.mockResolvedValue([
      table({ name: "T-stale", occupied: 1, latest_invoice_time: minutesAgo(45) }),
    ]);
    mockGetActiveTableOrders.mockResolvedValue(new Map());
    mockGetUserFullNames.mockResolvedValue(new Map());

    mockPosStore.posProfile.tableAttention = undefined as never;
    await renderCaptainTables();
    await flushAsync();
    expect(screen.getByText("T-stale")).toBeInTheDocument();
    expect(screen.queryByRole("img", { name: /Needs attention/ })).toBeNull();

    mockPosStore.posProfile.tableAttention = 30;
  });
});
