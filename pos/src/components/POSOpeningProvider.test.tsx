import { render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi, beforeEach } from "vitest";
import POSOpeningProvider from "./POSOpeningProvider";

let mockPathname = "/register";

vi.mock("react-router-dom", async () => {
  const actual = await vi.importActual("react-router-dom");
  return {
    ...actual,
    useLocation: () => ({ pathname: mockPathname }),
  };
});

const { mockCheckPOSOpening, mockValidatePOSClose, mockGetChecklist, mockPosProfile, mockSelectCounter } = vi.hoisted(() => ({
  mockSelectCounter: vi.fn(),
  mockCheckPOSOpening: vi.fn(),
  mockValidatePOSClose: vi.fn(),
  mockGetChecklist: vi.fn(),
  // Stable identity: a fresh object per render would re-trigger the
  // provider's posProfile effect on every state change and re-run
  // checkPOSStatus mid-assertion.
  mockPosProfile: { name: "POS-001", company: "Test", custom_daily_pos_close: 0 },
}));

vi.mock("../lib/pos-opening-api", () => ({
  checkPOSOpening: mockCheckPOSOpening,
  validatePOSClose: mockValidatePOSClose,
  parseFrappeError: (error: any) => {
    if (error?.httpStatus === 403) return "Permission denied";
    return null;
  },
  POSOpeningEntryRef: {},
}));

vi.mock("../lib/checklist-api", () => ({
  getChecklist: mockGetChecklist,
}));

vi.mock("./POSOpeningDialog", () => ({
  default: ({ state }: any) => <div data-testid="opening-dialog">{state}</div>,
}));

vi.mock("./POSOpeningScreen", () => ({
  default: ({ onSuccess }: any) => (
    <div data-testid="opening-screen">
      <button onClick={() => onSuccess()}>Open</button>
    </div>
  ),
}));

vi.mock("./ChecklistGateDialog", () => ({
  default: ({ onComplete }: any) => (
    <div data-testid="checklist-dialog">
      <button onClick={() => onComplete()}>Complete</button>
    </div>
  ),
}));

vi.mock("./POSClosingDialog", () => ({
  default: () => <div data-testid="closing-dialog">Closing</div>,
}));

vi.mock("../store/pos-store", () => ({
  usePOSStore: () => ({
    posProfile: mockPosProfile,
    selectCounter: mockSelectCounter,
    showVoluntaryClosing: false,
    setShowVoluntaryClosing: vi.fn(),
  }),
}));

vi.mock("../store/root-store", () => ({
  useRootStore: () => ({
    user: { name: "user1", roles: ["System Manager"] },
  }),
}));

vi.mock("../i18n", () => ({
  t: (key: string) => key,
}));

describe("POSOpeningProvider", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockPathname = "/register";
    mockGetChecklist.mockResolvedValue({ logStatus: "Complete" });
  });

  it("renders loading state initially", () => {
    mockCheckPOSOpening.mockImplementation(() => new Promise(() => {}));

    render(
      <POSOpeningProvider>
        <div>Test Content</div>
      </POSOpeningProvider>
    );

    expect(screen.getByText(/common.checking_pos_status/i)).toBeInTheDocument();
  });

  it("renders children when no blocking state", async () => {
    mockCheckPOSOpening.mockResolvedValueOnce({
      message: [{ name: "OPEN-001", company: "Test", pos_profile: "POS-001", period_start_date: "2024-01-01" }],
    });
    mockValidatePOSClose.mockResolvedValueOnce({ message: "Success" });

    render(
      <POSOpeningProvider>
        <div>Test Content</div>
      </POSOpeningProvider>
    );

    await waitFor(() => {
      expect(screen.getByText("Test Content")).toBeInTheDocument();
    }, { timeout: 2000 });
  });

  it("shows opening screen when no existing entry", async () => {
    mockCheckPOSOpening.mockResolvedValueOnce({ message: 1 });
    mockValidatePOSClose.mockResolvedValueOnce({ message: "Success" });

    render(
      <POSOpeningProvider>
        <div>Test Content</div>
      </POSOpeningProvider>
    );

    await waitFor(() => {
      expect(screen.getByTestId("opening-screen")).toBeInTheDocument();
    });
  });

  it("shows opening screen when check_opening_entry returns an empty list (ERPNext v16)", async () => {
    // v16's check_opening_entry returns [] where older versions returned 1;
    // both must land on the opening screen, not on a bare content render.
    mockCheckPOSOpening.mockResolvedValueOnce({ message: [] });
    mockValidatePOSClose.mockResolvedValueOnce({ message: "Success" });

    render(
      <POSOpeningProvider>
        <div>Test Content</div>
      </POSOpeningProvider>
    );

    await waitFor(() => {
      expect(screen.getByTestId("opening-screen")).toBeInTheDocument();
    });
    expect(screen.queryByText("Test Content")).not.toBeInTheDocument();
  });

  it("shows the opening screen before any checklist, as the counter is picked there", async () => {
    mockCheckPOSOpening.mockResolvedValue({ message: [] });
    mockGetChecklist.mockResolvedValue({ logStatus: null });

    render(
      <POSOpeningProvider>
        <div>Test Content</div>
      </POSOpeningProvider>
    );

    expect(await screen.findByTestId("opening-screen")).toBeInTheDocument();
    expect(screen.queryByTestId("checklist-dialog")).not.toBeInTheDocument();
  });

  it("shows dialog when permission denied", async () => {
    mockCheckPOSOpening.mockRejectedValueOnce({ httpStatus: 403 });

    render(
      <POSOpeningProvider>
        <div>Test Content</div>
      </POSOpeningProvider>
    );

    await waitFor(() => {
      expect(screen.getByTestId("opening-dialog")).toBeInTheDocument();
    });
  });

  it("handles cross-company open error", async () => {
    mockCheckPOSOpening.mockResolvedValueOnce({
      message: [{ name: "OPEN-001", company: "Other", pos_profile: "POS-001", period_start_date: "2024-01-01" }],
    });

    render(
      <POSOpeningProvider>
        <div>Test Content</div>
      </POSOpeningProvider>
    );

    await waitFor(() => {
      expect(screen.getByTestId("opening-dialog")).toBeInTheDocument();
    });
  });

  it("does not show opening screen on /dashboard when no existing entry", async () => {
    mockPathname = "/dashboard";
    mockCheckPOSOpening.mockResolvedValueOnce({ message: 1 });
    mockValidatePOSClose.mockResolvedValueOnce({ message: "Success" });

    render(
      <POSOpeningProvider>
        <div>Dashboard Content</div>
      </POSOpeningProvider>
    );

    await waitFor(() => {
      expect(screen.getByText("Dashboard Content")).toBeInTheDocument();
    });
    expect(screen.queryByTestId("opening-screen")).not.toBeInTheDocument();
  });

  it("does not show blocking dialog on /dashboard when daily close pending", async () => {
    mockPathname = "/dashboard";
    mockCheckPOSOpening.mockResolvedValueOnce({
      message: [{ name: "OPEN-001", pos_profile: "POS-001", company: "Test" }],
    });
    mockValidatePOSClose.mockResolvedValueOnce({ message: "Failed" });
    mockPosProfile.custom_daily_pos_close = 1;

    render(
      <POSOpeningProvider>
        <div>Dashboard Content</div>
      </POSOpeningProvider>
    );

    await waitFor(() => {
      expect(screen.getByText("Dashboard Content")).toBeInTheDocument();
    });
    expect(screen.queryByTestId("opening-dialog")).not.toBeInTheDocument();
    mockPosProfile.custom_daily_pos_close = 0;
  });

  it("shows opening screen when accessing /tables without existing entry", async () => {
    mockPathname = "/tables";
    mockCheckPOSOpening.mockResolvedValueOnce({ message: 1 });
    mockValidatePOSClose.mockResolvedValueOnce({ message: "Success" });

    render(
      <POSOpeningProvider>
        <div>Tables Content</div>
      </POSOpeningProvider>
    );

    await waitFor(() => {
      expect(screen.getByTestId("opening-screen")).toBeInTheDocument();
    });
    expect(screen.queryByText("Tables Content")).not.toBeInTheDocument();
  });

  it("shows opening screen when accessing /orders without existing entry", async () => {
    mockPathname = "/orders";
    mockCheckPOSOpening.mockResolvedValueOnce({ message: 1 });
    mockValidatePOSClose.mockResolvedValueOnce({ message: "Success" });

    render(
      <POSOpeningProvider>
        <div>Orders Content</div>
      </POSOpeningProvider>
    );

    await waitFor(() => {
      expect(screen.getByTestId("opening-screen")).toBeInTheDocument();
    });
    expect(screen.queryByText("Orders Content")).not.toBeInTheDocument();
  });
});

describe("POSOpeningProvider with two counters", () => {
  const openOn = (posProfile: string) =>
    mockCheckPOSOpening.mockResolvedValue({
      message: [{ name: "OPEN-1", company: "Test", pos_profile: posProfile }],
    });

  beforeEach(() => {
    vi.clearAllMocks();
    mockPathname = "/register";
    mockGetChecklist.mockResolvedValue({ logStatus: "Complete" });
  });

  it("loads the counter of the open shift instead of blocking", async () => {
    mockSelectCounter.mockResolvedValue(undefined);
    openOn("POS-002");
    render(<POSOpeningProvider><div>app</div></POSOpeningProvider>);

    await waitFor(() => expect(mockSelectCounter).toHaveBeenCalledWith("POS-002"));
    expect(screen.queryByTestId("opening-dialog")).not.toBeInTheDocument();
  });

  it("stays blocked when the counter of the shift may not be used", async () => {
    mockSelectCounter.mockRejectedValue(new Error("not permitted"));
    openOn("OTHER");
    render(<POSOpeningProvider><div>app</div></POSOpeningProvider>);

    expect(await screen.findByTestId("opening-dialog")).toHaveTextContent("crossCompanyOpen");
  });

  it("leaves the counter alone on captain screens", async () => {
    mockPathname = "/order";
    openOn("POS-002");
    render(<POSOpeningProvider><div>captain</div></POSOpeningProvider>);

    expect(screen.getByText("captain")).toBeInTheDocument();
    expect(mockCheckPOSOpening).not.toHaveBeenCalled();
    expect(mockSelectCounter).not.toHaveBeenCalled();
  });
});
