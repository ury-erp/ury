import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useRef } from "react";
import ChatWidget, { ChatWidgetRefProvider, AiEnabledProvider } from "./ChatWidget";
import { ActiveReportProvider } from "./ActiveReportContext";
import { MemoryRouter } from "react-router-dom";

// Mock lucide-react
vi.mock("lucide-react", () => ({
  MessageCircle: () => <span data-testid="message-circle">MessageCircle</span>,
  X: () => <span>X</span>,
  Send: () => <span>Send</span>,
  Sparkles: () => <span>Sparkles</span>,
  Maximize2: () => <span>Maximize2</span>,
  Minimize2: () => <span>Minimize2</span>,
  CheckCircle: () => <span>CheckCircle</span>,
  XCircle: () => <span>XCircle</span>,
  Info: () => <span>Info</span>,
  Bell: () => <span>Bell</span>,
  Users: () => <span>Users</span>,
  LogOut: () => <span>LogOut</span>,
  Activity: () => <span>Activity</span>,
  Gauge: () => <span>Gauge</span>,
  PackageSearch: () => <span>PackageSearch</span>,
  ArrowRight: () => <span>ArrowRight</span>,
  Star: () => <span>Star</span>,
  TrendingUp: () => <span>TrendingUp</span>,
}));

// Mock @ury/ui
vi.mock("@ury/ui", () => ({
  cn: (...args: unknown[]) => args.filter(Boolean).join(" "),
  buttonVariants: () => "button-variant",
  ChatMarkdown: ({ children }: { children: string }) => (
    <div data-testid="chat-markdown">{children}</div>
  ),
}));

// Mock @ury/core
const mockCall = {
  post: vi.fn(),
};

vi.mock("@ury/core", () => ({
  call: mockCall,
}));

// Mock reportNavigation
vi.mock("./reportNavigation", () => ({
  resolveReportNavigation: vi.fn(() => null),
  navigateToReportSlug: vi.fn(),
}));

describe("ChatWidget", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockCall.post.mockResolvedValue({
      message: {
        available: true,
        conversation_id: "conv-123",
      },
    });
  });

  const ChatWidgetTestWrapper = (props: { aiEnabled: boolean }) => {
    const chatRef = useRef(null);
    
    return (
      <ActiveReportProvider>
        <ChatWidgetRefProvider chatRef={chatRef}>
          <AiEnabledProvider enabled={props.aiEnabled}>
            <ChatWidget ref={chatRef} />
          </AiEnabledProvider>
        </ChatWidgetRefProvider>
      </ActiveReportProvider>
    );
  };

  it.each([
    ["/register", "bottom-1", "end-3"],
    ["/orders", "bottom-5", "right-5"],
  ])("places the button for %s", (path, ...classes) => {
    render(
      <MemoryRouter initialEntries={[path]}>
        <ChatWidgetTestWrapper aiEnabled={true} />
      </MemoryRouter>
    );
    const dock = screen.getByRole("button", { name: /open/i }).parentElement!;
    classes.forEach((name) => expect(dock.className).toContain(name));
  });

  it("renders floating button when AI is enabled", () => {
    render(<ChatWidgetTestWrapper aiEnabled={true} />);
    expect(screen.getByLabelText("Open assistant chat")).toBeInTheDocument();
  });

  it("renders floating button even when AI is disabled", () => {
    render(<ChatWidgetTestWrapper aiEnabled={false} />);
    expect(screen.getByLabelText("Open assistant chat")).toBeInTheDocument();
  });

  it("opens chat panel when button is clicked", async () => {
    const user = userEvent.setup();
    render(<ChatWidgetTestWrapper aiEnabled={true} />);

    const button = screen.getByLabelText("Open assistant chat");
    await user.click(button);

    await waitFor(() => {
      expect(screen.getByText("HUF")).toBeInTheDocument();
    });
  });

  it("closes chat panel when X button is clicked", async () => {
    const user = userEvent.setup();
    render(<ChatWidgetTestWrapper aiEnabled={true} />);

    const openButton = screen.getByLabelText("Open assistant chat");
    await user.click(openButton);

    await waitFor(() => {
      expect(screen.getByLabelText("Close chat")).toBeInTheDocument();
    });

    const closeButton = screen.getByLabelText("Close chat");
    await user.click(closeButton);

    expect(screen.queryByLabelText("Close chat")).not.toBeInTheDocument();
  });

  it("displays HUF branding in header", async () => {
    const user = userEvent.setup();
    render(<ChatWidgetTestWrapper aiEnabled={true} />);

    const button = screen.getByLabelText("Open assistant chat");
    await user.click(button);

    await waitFor(() => {
      expect(screen.getAllByText("HUF").length).toBeGreaterThan(0);
    });
  });

  it("displays floating button with message icon", () => {
    render(<ChatWidgetTestWrapper aiEnabled={true} />);
    expect(screen.getByTestId("message-circle")).toBeInTheDocument();
  });

  it("renders assistant replies through ChatMarkdown and user text as plain text", async () => {
    const user = userEvent.setup();
    mockCall.post.mockImplementation(async (method: string) => {
      if (method.endsWith("send_chat_message")) {
        return { message: { available: true, response: { success: true, response: "**Sales** are up" } } };
      }
      return { message: { available: true, conversation_id: "conv-123" } };
    });
    render(<ChatWidgetTestWrapper aiEnabled={true} />);

    await user.click(screen.getByLabelText("Open assistant chat"));
    const input = await screen.findByPlaceholderText("Ask HUF about tonight…");
    await waitFor(() => expect(input).not.toBeDisabled());
    await waitFor(() => expect(screen.queryByText("Connecting…")).not.toBeInTheDocument());
    await user.type(input, "how are sales?{Enter}");

    const md = await screen.findByTestId("chat-markdown");
    expect(md).toHaveTextContent("**Sales** are up");
    expect(screen.getByText("how are sales?")).not.toHaveAttribute("data-testid", "chat-markdown");
  });

  it("toggles expanded size from the header", async () => {
    const user = userEvent.setup();
    render(<ChatWidgetTestWrapper aiEnabled={true} />);
    await user.click(screen.getByLabelText("Open assistant chat"));
    await user.click(await screen.findByLabelText("Expand chat"));
    expect(screen.getByLabelText("Shrink chat")).toBeInTheDocument();
  });
});
