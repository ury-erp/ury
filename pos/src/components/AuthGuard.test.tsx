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

describe("AuthGuard", () => {
  beforeEach(() => {
    mockUseRootStore.mockReturnValue({
      checkAuth: vi.fn(),
      user: null,
      isLoading: false,
      error: null,
      fetchPosProfile: vi.fn(),
      posProfile: null,
      configLoading: false,
      configError: null,
      hasAccess: false,
      allowedRoles: ["POS User"],
    });
  });

  it("shows loading state while auth is loading", () => {
    mockUseRootStore.mockReturnValue({
      checkAuth: vi.fn(),
      user: null,
      isLoading: true,
      error: null,
      fetchPosProfile: vi.fn(),
      posProfile: null,
      configLoading: false,
      configError: null,
      hasAccess: false,
      allowedRoles: ["POS User"],
    });

    render(<AuthGuard><div>Content</div></AuthGuard>);

    expect(screen.getByTestId("spinner")).toBeInTheDocument();
  });

  it("shows error message when auth error occurs", () => {
    mockUseRootStore.mockReturnValue({
      checkAuth: vi.fn(),
      user: null,
      isLoading: false,
      error: "Auth failed",
      fetchPosProfile: vi.fn(),
      posProfile: null,
      configLoading: false,
      configError: null,
      hasAccess: false,
      allowedRoles: ["POS User"],
    });

    render(<AuthGuard><div>Content</div></AuthGuard>);

    expect(screen.getByText("auth.access_denied")).toBeInTheDocument();
    expect(screen.getByText("Auth failed")).toBeInTheDocument();
  });

  it("shows POS profile configuration error for cashier", () => {
    mockUseRootStore.mockReturnValue({
      checkAuth: vi.fn(),
      user: cashierUser,
      isLoading: false,
      error: null,
      fetchPosProfile: vi.fn(),
      posProfile: null,
      configLoading: false,
      configError: null,
      hasAccess: true,
      allowedRoles: ["POS User"],
    });

    render(<AuthGuard><div>Content</div></AuthGuard>);

    expect(screen.getByText("auth.configuration_error")).toBeInTheDocument();
  });

  it("shows permission denied when cashier does not have access", () => {
    mockUseRootStore.mockReturnValue({
      checkAuth: vi.fn(),
      user: cashierUser,
      isLoading: false,
      error: null,
      fetchPosProfile: vi.fn(),
      posProfile: { name: "pos1" },
      configLoading: false,
      configError: null,
      hasAccess: false,
      allowedRoles: ["POS User"],
    });

    render(<AuthGuard><div>Content</div></AuthGuard>);

    expect(screen.getByText("auth.permission_required")).toBeInTheDocument();
    expect(screen.getByText(/POS User/)).toBeInTheDocument();
  });

  it("renders children when cashier is authenticated and authorized", () => {
    mockUseRootStore.mockReturnValue({
      checkAuth: vi.fn(),
      user: cashierUser,
      isLoading: false,
      error: null,
      fetchPosProfile: vi.fn(),
      posProfile: { name: "pos1" },
      configLoading: false,
      configError: null,
      hasAccess: true,
      allowedRoles: ["POS User"],
    });

    render(<AuthGuard><div>Protected Content</div></AuthGuard>);

    expect(screen.getByText("Protected Content")).toBeInTheDocument();
  });

  it("renders restriction screen for non-cashier authenticated users", () => {
    mockUseRootStore.mockReturnValue({
      checkAuth: vi.fn(),
      user: managerUser,
      isLoading: false,
      error: null,
      fetchPosProfile: vi.fn(),
      posProfile: null,
      configLoading: false,
      configError: null,
      hasAccess: false,
      allowedRoles: ["POS User"],
    });

    render(<AuthGuard><div>Content</div></AuthGuard>);

    expect(screen.getByText("auth.permission_required")).toBeInTheDocument();
    expect(screen.getByText("auth.pos_access_restricted_message")).toBeInTheDocument();
    expect(screen.queryByText("Protected Content")).not.toBeInTheDocument();
  });

  it("does not fetch POS profile for non-cashier users", () => {
    const fetchPosProfile = vi.fn();
    mockUseRootStore.mockReturnValue({
      checkAuth: vi.fn(),
      user: managerUser,
      isLoading: false,
      error: null,
      fetchPosProfile,
      posProfile: null,
      configLoading: false,
      configError: null,
      hasAccess: false,
      allowedRoles: ["POS User"],
    });

    render(<AuthGuard><div>Content</div></AuthGuard>);

    expect(fetchPosProfile).not.toHaveBeenCalled();
  });

  it("does not show config loading spinner for non-cashier users", () => {
    mockUseRootStore.mockReturnValue({
      checkAuth: vi.fn(),
      user: managerUser,
      isLoading: false,
      error: null,
      fetchPosProfile: vi.fn(),
      posProfile: null,
      configLoading: true,
      configError: null,
      hasAccess: false,
      allowedRoles: ["POS User"],
    });

    render(<AuthGuard><div>Content</div></AuthGuard>);

    expect(screen.queryByTestId("spinner")).not.toBeInTheDocument();
  });

  it("calls checkAuth on mount", () => {
    const checkAuth = vi.fn();
    mockUseRootStore.mockReturnValue({
      checkAuth,
      user: null,
      isLoading: false,
      error: null,
      fetchPosProfile: vi.fn(),
      posProfile: null,
      configLoading: false,
      configError: null,
      hasAccess: false,
      allowedRoles: ["POS User"],
    });

    render(<AuthGuard><div>Content</div></AuthGuard>);

    expect(checkAuth).toHaveBeenCalled();
  });

  it("calls fetchPosProfile when cashier user becomes available", () => {
    const fetchPosProfile = vi.fn();
    mockUseRootStore.mockReturnValue({
      checkAuth: vi.fn(),
      user: cashierUser,
      isLoading: false,
      error: null,
      fetchPosProfile,
      posProfile: null,
      configLoading: false,
      configError: null,
      hasAccess: true,
      allowedRoles: ["POS User"],
    });

    render(<AuthGuard><div>Content</div></AuthGuard>);

    expect(fetchPosProfile).toHaveBeenCalled();
  });

  it("allows dual Manager + Cashier users", () => {
    mockUseRootStore.mockReturnValue({
      checkAuth: vi.fn(),
      user: { name: "dual1", roles: ["URY Manager", "URY Cashier"] },
      isLoading: false,
      error: null,
      fetchPosProfile: vi.fn(),
      posProfile: { name: "pos1" },
      configLoading: false,
      configError: null,
      hasAccess: true,
      allowedRoles: ["POS User"],
    });

    render(<AuthGuard><div>Protected Content</div></AuthGuard>);

    expect(screen.getByText("Protected Content")).toBeInTheDocument();
  });
});
