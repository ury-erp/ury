import React from "react";
import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import AuthGuard from "./AuthGuard";

const mockUseRootStore = vi.fn();

vi.mock("../store/root-store", () => ({
  useRootStore: () => mockUseRootStore(),
}));

vi.mock("@ury/ui", () => ({
  Button: ({ children, ...props }: React.ButtonHTMLAttributes<HTMLButtonElement> & { children: React.ReactNode }) => <button {...props}>{children}</button>,
  Spinner: ({ message }: { message?: React.ReactNode }) => <div data-testid="spinner">{message}</div>,
}));

vi.mock("lucide-react", () => ({
  RefreshCw: () => <div>RefreshIcon</div>,
  ShieldAlert: () => <div>ShieldIcon</div>,
  LayoutDashboard: () => <div>DashboardIcon</div>,
  Utensils: () => <div>UtensilsIcon</div>,
}));

vi.mock("../i18n", () => ({
  t: (key: string, params?: Record<string, string | number>) =>
    params ? `${key} ${Object.values(params).join(" ")}` : key,
}));

vi.mock("../captain/hooks/useCaptainContext", () => ({
  useCaptainContext: () => ({
    capabilities: { canTakeTableOrders: true },
    branch: "B1",
    context: {
      branch: "B1",
      pos_profile: { role_allowed_for_billing: true, transfer_role_permissions: false },
    },
    isLoading: false,
    error: null,
  }),
}));

const cashierUser = { name: "cashier1", roles: ["URY Cashier"] };
const managerUser = { name: "manager1", roles: ["URY Manager"] };
const customRoleUser = { name: "custom1", roles: ["Billing Clerk"] };
const noAccessUser = { name: "guestuser", roles: ["Some Role"] };

const baseState = {
  checkAuth: vi.fn(),
  user: null,
  isLoading: false,
  error: null,
  fetchPosProfile: vi.fn(),
  posProfile: null,
  hasAccess: false,
};

describe("AuthGuard", () => {
  beforeEach(() => {
    mockUseRootStore.mockReturnValue({ ...baseState });
  });

  it("shows loading state while auth is loading", () => {
    mockUseRootStore.mockReturnValue({
      ...baseState,
      isLoading: true,
    });

    render(<AuthGuard><div>Content</div></AuthGuard>);

    expect(screen.getByTestId("spinner")).toBeInTheDocument();
  });

  it("shows error message when auth error occurs", () => {
    mockUseRootStore.mockReturnValue({
      ...baseState,
      error: "Auth failed",
    });

    render(<AuthGuard><div>Content</div></AuthGuard>);

    expect(screen.getByText("auth.access_denied")).toBeInTheDocument();
    expect(screen.getByText("Auth failed")).toBeInTheDocument();
  });

  it("shows POS profile configuration error when no profile is found", () => {
    mockUseRootStore.mockReturnValue({
      ...baseState,
      user: cashierUser,
      hasAccess: true,
    });

    render(<AuthGuard><div>Content</div></AuthGuard>);

    expect(screen.getByText("auth.configuration_error")).toBeInTheDocument();
  });

  it("shows permission denied when user is authenticated but not authorized", () => {
    mockUseRootStore.mockReturnValue({
      ...baseState,
      user: noAccessUser,
      posProfile: { name: "pos1" },
      hasAccess: false,
    });

    render(<AuthGuard><div>Content</div></AuthGuard>);

    expect(screen.getByText("auth.permission_required")).toBeInTheDocument();
    expect(screen.getByText("auth.pos_access_restricted_message")).toBeInTheDocument();
    expect(screen.queryByText("Content")).not.toBeInTheDocument();
  });

  it("renders children when cashier is authenticated and authorized", () => {
    mockUseRootStore.mockReturnValue({
      ...baseState,
      user: cashierUser,
      posProfile: { name: "pos1" },
      hasAccess: true,
    });

    render(<AuthGuard><div>Protected Content</div></AuthGuard>);

    expect(screen.getByText("Protected Content")).toBeInTheDocument();
  });

  it("renders children when a non-cashier user is granted access via POS Profile config", () => {
    mockUseRootStore.mockReturnValue({
      ...baseState,
      user: customRoleUser,
      posProfile: { name: "pos1" },
      hasAccess: true,
    });

    render(<AuthGuard><div>Protected Content</div></AuthGuard>);

    expect(screen.getByText("Protected Content")).toBeInTheDocument();
  });

  it("renders restriction screen for non-cashier authenticated users without access", () => {
    mockUseRootStore.mockReturnValue({
      ...baseState,
      user: managerUser,
      posProfile: { name: "pos1" },
      hasAccess: false,
    });

    render(<AuthGuard><div>Content</div></AuthGuard>);

    expect(screen.getByText("auth.permission_required")).toBeInTheDocument();
    expect(screen.getByText("auth.pos_access_restricted_message")).toBeInTheDocument();
    expect(screen.queryByText("Content")).not.toBeInTheDocument();
  });

  it("fetches POS profile for all authenticated users", () => {
    const fetchPosProfile = vi.fn();
    mockUseRootStore.mockReturnValue({
      ...baseState,
      user: managerUser,
      fetchPosProfile,
    });

    render(<AuthGuard><div>Content</div></AuthGuard>);

    expect(fetchPosProfile).toHaveBeenCalled();
  });

  it("shows config loading spinner for all authenticated users while profile resolves", () => {
    mockUseRootStore.mockReturnValue({
      ...baseState,
      user: managerUser,
      isLoading: true,
    });

    render(<AuthGuard><div>Content</div></AuthGuard>);

    expect(screen.getByTestId("spinner")).toBeInTheDocument();
  });

  it("calls checkAuth on mount", () => {
    const checkAuth = vi.fn();
    mockUseRootStore.mockReturnValue({
      ...baseState,
      checkAuth,
    });

    render(<AuthGuard><div>Content</div></AuthGuard>);

    expect(checkAuth).toHaveBeenCalled();
  });

  it("calls fetchPosProfile when any authenticated user becomes available", () => {
    const fetchPosProfile = vi.fn();
    mockUseRootStore.mockReturnValue({
      ...baseState,
      user: cashierUser,
      fetchPosProfile,
    });

    render(<AuthGuard><div>Content</div></AuthGuard>);

    expect(fetchPosProfile).toHaveBeenCalled();
  });

  it("allows dual Manager + Cashier users", () => {
    mockUseRootStore.mockReturnValue({
      ...baseState,
      user: { name: "dual1", roles: ["URY Manager", "URY Cashier"] },
      posProfile: { name: "pos1" },
      hasAccess: true,
    });

    render(<AuthGuard><div>Protected Content</div></AuthGuard>);

    expect(screen.getByText("Protected Content")).toBeInTheDocument();
  });
});
