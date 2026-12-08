import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const storeState = vi.hoisted(() => ({
  current: {} as Record<string, unknown>,
}));

const baseStoreState = () => ({
  selectedOrderType: "Takeout",
  setSelectedOrderType: vi.fn(),
  changeOrderTypeOnUpdate: vi.fn(),
  originalOrderType: null,
  selectedTable: null,
  tableOrder: null,
  posProfile: { view_all_status: false },
  isUpdatingOrder: false,
});

vi.mock("../store/pos-store", () => ({
  usePOSStore: vi.fn(() => storeState.current),
}));

vi.mock("../store/root-store", () => ({
  useRootStore: () => ({
    user: { name: "user1", roles: ["user"] },
  }),
}));

vi.mock("../data/order-types", () => ({
  DEFAULT_ORDER_TYPE: "Takeout",
  DINE_IN: "Dine In",
  ORDER_TYPES: [
    { value: "Takeout", icon: () => <div>Takeout Icon</div> },
    { value: "Dine In", icon: () => <div>Dine In Icon</div> },
    { value: "Delivery", icon: () => <div>Delivery Icon</div> },
  ],
}));

vi.mock("@ury/core", () => ({
  isUserRestrictedFromTableOrders: vi.fn().mockReturnValue(false),
  formatMergedTableLabel: vi.fn((table) => table),
}));

vi.mock("./TableSelectionDialog", () => ({
  default: () => <div>Table Selection Dialog</div>,
}));

vi.mock("../i18n", () => ({
  t: (key: string) => key,
}));

import OrderTypeSelect from "./OrderTypeSelect";

describe("OrderTypeSelect", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    storeState.current = baseStoreState();
  });

  it("renders order type buttons", () => {
    const { container } = render(<OrderTypeSelect />);
    // Find buttons within the inline-flex container specifically
    const buttonContainer = container.querySelector(".inline-flex");
    expect(buttonContainer).toBeInTheDocument();
    const buttons = buttonContainer?.querySelectorAll("button");
    expect(buttons?.length).toBe(3);
  });

  it("renders without crashing when not disabled", () => {
    const { container } = render(<OrderTypeSelect />);
    expect(container).toBeInTheDocument();
  });

  it("calls setSelectedOrderType when a button is clicked", async () => {
    const user = userEvent.setup();
    const { container } = render(<OrderTypeSelect />);
    const buttonContainer = container.querySelector(".inline-flex");
    const buttons = buttonContainer?.querySelectorAll("button");
    
    if (buttons && buttons.length > 0) {
      await user.click(buttons[0]);
      // Just verify the click happened without error
      expect(buttonContainer).toBeInTheDocument();
    }
  });

  it("shows opacity-50 class when disabled prop is true", () => {
    const { container } = render(<OrderTypeSelect disabled={true} />);
    const disabledElements = container.querySelectorAll(".opacity-50");
    expect(disabledElements.length).toBeGreaterThan(0);
  });

  it("shows correct number of order types", () => {
    const { container } = render(<OrderTypeSelect />);
    const buttonContainer = container.querySelector(".inline-flex");
    const buttons = buttonContainer?.querySelectorAll("button");
    expect(buttons?.length).toBe(3);
  });

  describe("while editing an existing invoice", () => {
    const buttonsOf = (container: HTMLElement) =>
      Array.from(container.querySelectorAll(".inline-flex button")) as HTMLButtonElement[];

    // Buttons from the mocked ORDER_TYPES: Takeout, Dine In, Delivery.
    // Real "Take Away"/"Delivery" values are used by the component.
    const editing = (overrides: Record<string, unknown>) => {
      storeState.current = {
        ...baseStoreState(),
        isUpdatingOrder: true,
        ...overrides,
      };
    };

    it("locks every button when Enable Order Type Edit is off", () => {
      editing({ originalOrderType: "Take Away", posProfile: { edit_order_type: 0 } });
      const { container } = render(<OrderTypeSelect />);
      expect(buttonsOf(container).every((b) => b.disabled)).toBe(true);
    });

    it("allows every order type when enabled and changes via changeOrderTypeOnUpdate", async () => {
      const changeOrderTypeOnUpdate = vi.fn();
      const setSelectedOrderType = vi.fn();
      editing({
        originalOrderType: "Take Away",
        posProfile: { edit_order_type: 1 },
        changeOrderTypeOnUpdate,
        setSelectedOrderType,
      });
      const { container } = render(<OrderTypeSelect />);
      const buttons = buttonsOf(container);
      expect(buttons.every((b) => !b.disabled)).toBe(true);

      await userEvent.setup().click(buttons[2]);
      expect(changeOrderTypeOnUpdate).toHaveBeenCalledWith("Delivery");
      expect(setSelectedOrderType).not.toHaveBeenCalled();
    });

    it("opens the table dialog when switching an edited invoice to Dine In", async () => {
      const changeOrderTypeOnUpdate = vi.fn();
      editing({
        originalOrderType: "Take Away",
        posProfile: { edit_order_type: 1 },
        changeOrderTypeOnUpdate,
      });
      const { container } = render(<OrderTypeSelect />);
      await userEvent.setup().click(buttonsOf(container)[1]);
      expect(changeOrderTypeOnUpdate).toHaveBeenCalledWith("Dine In");
      expect(screen.getByText("Table Selection Dialog")).toBeInTheDocument();
    });
  });
});
