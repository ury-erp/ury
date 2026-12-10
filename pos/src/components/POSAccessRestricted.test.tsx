import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import POSAccessRestricted from "./POSAccessRestricted";

const { mockUseCaptainContext } = vi.hoisted(() => ({
  mockUseCaptainContext: vi.fn(),
}));

vi.mock("../captain/hooks/useCaptainContext", () => ({
  useCaptainContext: mockUseCaptainContext,
}));

vi.mock("@ury/ui", () => ({
  Button: ({ children, onClick, variant, ...props }: React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: string; children: React.ReactNode }) => (
    <button onClick={onClick} data-variant={variant} {...props}>{children}</button>
  ),
}));

const assignMock = vi.fn();

describe("POSAccessRestricted", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockUseCaptainContext.mockReturnValue({
      capabilities: { canTakeTableOrders: true },
      branch: "B1",
      context: {
        branch: "B1",
        pos_profile: {
          role_allowed_for_billing: true,
          transfer_role_permissions: false,
        },
      },
      isLoading: false,
      error: null,
    });
    Object.defineProperty(window, "location", {
      value: { href: "", pathname: "/pos/register", search: "", assign: assignMock },
      writable: true,
    });
    window.location.href = "";
    (window as unknown as { frappe: { boot: Record<string, unknown> } }).frappe = { boot: {} };
  });

  const setBootHome = (path: string) => {
    (window as unknown as { frappe: { boot: Record<string, unknown> } }).frappe.boot.ury_role_home_page = path;
  };

  it("renders the restriction message", () => {
    render(<POSAccessRestricted roles={["URY Manager"]} />);
    expect(screen.getByText("Permission Required")).toBeInTheDocument();
    expect(
      screen.getByText(
        "You don't have permission to access the POS. POS access is restricted to authorized Cashier users. Please navigate to your respective workspace."
      )
    ).toBeInTheDocument();
  });

  it("navigates to the manager dashboard", () => {
    render(<POSAccessRestricted roles={["URY Manager"]} />);
    fireEvent.click(screen.getByText("Back to Dashboard"));
    expect(window.location.href).toBe("/ury/dashboard");
  });

  it("navigates to the production board for department heads", () => {
    render(<POSAccessRestricted roles={["URY Department Head"]} />);
    fireEvent.click(screen.getByText("Back to Dashboard"));
    expect(window.location.href).toBe("/ury/production-board");
  });

  it("uses boot role home page when available and not a POS path", () => {
    setBootHome("/ury/production-board");
    render(<POSAccessRestricted roles={["Some Role"]} />);
    fireEvent.click(screen.getByText("Back to Dashboard"));
    expect(window.location.href).toBe("/ury/production-board");
  });

  it("falls back to /app when no specific dashboard applies", () => {
    render(<POSAccessRestricted roles={["Some Role"]} />);
    fireEvent.click(screen.getByText("Back to Dashboard"));
    expect(window.location.href).toBe("/app");
  });

  it("does not use a POS home page from boot to avoid loops", () => {
    setBootHome("/pos/dashboard");
    render(<POSAccessRestricted roles={["Some Role"]} />);
    fireEvent.click(screen.getByText("Back to Dashboard"));
    expect(window.location.href).toBe("/app");
  });

  it("shows the Serve link when the user can take table orders", () => {
    render(<POSAccessRestricted roles={["URY Manager"]} />);
    expect(screen.getByText("Go to URY Serve")).toBeInTheDocument();
  });

  it("hides the Serve link while context is loading", () => {
    mockUseCaptainContext.mockReturnValue({
      capabilities: null,
      branch: null,
      context: null,
      isLoading: true,
      error: null,
    });
    render(<POSAccessRestricted roles={["URY Manager"]} />);
    expect(screen.queryByText("Go to URY Serve")).not.toBeInTheDocument();
  });

  it("hides the Serve link on context error", () => {
    mockUseCaptainContext.mockReturnValue({
      capabilities: null,
      branch: null,
      context: null,
      isLoading: false,
      error: "Failed to load context",
    });
    render(<POSAccessRestricted roles={["URY Manager"]} />);
    expect(screen.queryByText("Go to URY Serve")).not.toBeInTheDocument();
  });

  it("hides the Serve link when the user cannot take table orders", () => {
    mockUseCaptainContext.mockReturnValue({
      capabilities: { canTakeTableOrders: false },
      branch: "B1",
      context: {
        branch: "B1",
        pos_profile: {
          role_allowed_for_billing: true,
          transfer_role_permissions: false,
        },
      },
      isLoading: false,
      error: null,
    });
    render(<POSAccessRestricted roles={["URY Manager"]} />);
    expect(screen.queryByText("Go to URY Serve")).not.toBeInTheDocument();
  });

  it("hides the Serve link when there is no branch", () => {
    mockUseCaptainContext.mockReturnValue({
      capabilities: { canTakeTableOrders: true },
      branch: null,
      context: {
        branch: null,
        pos_profile: {
          role_allowed_for_billing: true,
          transfer_role_permissions: false,
        },
      },
      isLoading: false,
      error: null,
    });
    render(<POSAccessRestricted roles={["URY Manager"]} />);
    expect(screen.queryByText("Go to URY Serve")).not.toBeInTheDocument();
  });

  it("navigates to /ury/serve when the Serve link is clicked", () => {
    render(<POSAccessRestricted roles={["URY Manager"]} />);
    fireEvent.click(screen.getByText("Go to URY Serve"));
    expect(window.location.href).toBe("/ury/serve");
  });

  it("hides the Serve link for users without a fixed or capability Serve role", () => {
    mockUseCaptainContext.mockReturnValue({
      capabilities: { canTakeTableOrders: true },
      branch: "B1",
      context: {
        branch: "B1",
        pos_profile: {
          role_allowed_for_billing: false,
          transfer_role_permissions: false,
        },
      },
      isLoading: false,
      error: null,
    });
    render(<POSAccessRestricted roles={["Some Other Role"]} />);
    expect(screen.queryByText("Go to URY Serve")).not.toBeInTheDocument();
  });
});
