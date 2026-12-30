import { beforeEach, describe, expect, it, vi } from "vitest";
import { flushPromises, mount } from "@vue/test-utils";

const api = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), listeners: {} }));

vi.mock("frappe-js-sdk", () => ({
  FrappeApp: class {
    auth() {
      return { getLoggedInUser: () => Promise.resolve("manager@example.com") };
    }
    call() {
      return { get: api.get, post: api.post };
    }
  },
}));
vi.mock("socket.io-client", () => ({
  default: () => ({ on: (event, handler) => (api.listeners[event] = handler) }),
}));
vi.mock("masonry-layout", () => ({ default: class { layout() {} } }));

const RESOLVE = "ury.ury.api.ury_kot_cancellation_service.resolve_cancellation_disposition";

const item = (name, extra = {}) => ({
  name,
  item_name: "Chicken Biryani",
  quantity: 3,
  cancelled_qty: 1,
  disposition: "Pending",
  ...extra,
});
const ticket = (type, kot_items) => ({
  name: "CNCL-1",
  type,
  production: "Kitchen",
  invoice: "INV-3165",
  time: "12:00:00",
  kot_items,
});

async function mountKot(kots, can_clear_cancelled = true) {
  api.get.mockResolvedValue({
    message: { KOT: kots, Branch: "URY", audio_alert: 0, can_clear_cancelled },
  });
  const { default: Kot } = await import("./kot.vue");
  const wrapper = mount(Kot, { props: { production: "Kitchen" } });
  await flushPromises();
  return wrapper;
}
const button = (wrapper, text) => wrapper.findAll("button").find((b) => b.text() === text);

describe("cancel tickets on the kitchen screen", () => {
  beforeEach(() => {
    global.fetch = vi.fn().mockResolvedValue({ json: async () => ({ message: { site_name: "test" } }) });
    vi.spyOn(console, "log").mockImplementation(() => {});
    vi.spyOn(console, "error").mockImplementation(() => {});
    api.get.mockReset();
    api.post.mockReset();
  });

  it("has no Confirm button and does not open the Serve overlay", async () => {
    const wrapper = await mountKot([ticket("Partially cancelled", [item("R1")])]);
    await wrapper.find(".flex.justify-between.items-start").trigger("click");

    expect(button(wrapper, "Confirm")).toBeUndefined();
    expect(button(wrapper, "Serve").classes()).toContain("hidden");
  });

  it("shows a note instead of the buttons to a non-manager", async () => {
    const wrapper = await mountKot([ticket("Partially cancelled", [item("R1")])], false);

    expect(wrapper.find('[data-testid="manager-note"]').text()).toBe("A manager must clear this");
    expect(button(wrapper, "Return to Stock")).toBeUndefined();
    expect(button(wrapper, "Mark as Wasted")).toBeUndefined();
  });

  it("asks before saving, and No saves nothing", async () => {
    const wrapper = await mountKot([ticket("Partially cancelled", [item("R1")])]);
    await button(wrapper, "Return to Stock").trigger("click");

    expect(wrapper.find('[data-testid="disposition-question"]').text()).toBe(
      "Return 1 x Chicken Biryani to stock?"
    );
    await wrapper.find('[data-testid="disposition-no"]').trigger("click");

    expect(api.post).not.toHaveBeenCalled();
    expect(button(wrapper, "Return to Stock")).toBeDefined();
  });

  it("removes the ticket once the server closes it", async () => {
    api.post.mockResolvedValue({ message: { kot_closed: true } });
    const wrapper = await mountKot([ticket("Cancelled", [item("R1")])]);
    await button(wrapper, "Mark as Wasted").trigger("click");
    await wrapper.find('[data-testid="disposition-yes"]').trigger("click");
    await flushPromises();

    expect(api.post).toHaveBeenCalledWith(RESOLVE, {
      kot: "CNCL-1",
      item_row_name: "R1",
      disposition: "waste",
      qty: 1,
    });
    expect(wrapper.text()).not.toContain("Chicken Biryani");
  });

  it("keeps the ticket while another item is undecided", async () => {
    api.post.mockResolvedValue({ message: { kot_closed: false } });
    const wrapper = await mountKot([ticket("Cancelled", [item("R1"), item("R2", { item_name: "Naan" })])]);
    await button(wrapper, "Return to Stock").trigger("click");
    await wrapper.find('[data-testid="disposition-yes"]').trigger("click");
    await flushPromises();

    expect(wrapper.text()).toContain("Naan");
    expect(button(wrapper, "Return to Stock")).toBeDefined();
  });

  it("keeps the ticket and its buttons when saving fails", async () => {
    window.alert = vi.fn();
    api.post.mockRejectedValue({
      message: "There was an error.",
      _server_messages: JSON.stringify([JSON.stringify({ message: "<b>Salad</b> is not allowed" })]),
    });
    const wrapper = await mountKot([ticket("Partially cancelled", [item("R1")])]);
    await button(wrapper, "Mark as Wasted").trigger("click");
    await wrapper.find('[data-testid="disposition-yes"]').trigger("click");
    await flushPromises();

    expect(window.alert).toHaveBeenCalledWith("Salad is not allowed");
    expect(button(wrapper, "Mark as Wasted")).toBeDefined();
  });

  it("keeps an order ticket on screen when serving fails", async () => {
    window.alert = vi.fn();
    api.post.mockRejectedValue(new Error("Network Error"));
    const wrapper = await mountKot([ticket("New Order", [item("R1")])]);

    await button(wrapper, "Serve").trigger("click");
    await flushPromises();

    expect(window.alert).toHaveBeenCalledWith("Network Error");
    expect(wrapper.text()).toContain("Chicken Biryani");
  });

  it("still lets an order ticket be served", async () => {
    const wrapper = await mountKot([ticket("New Order", [item("R1", { cancelled_qty: 0 })])]);
    await wrapper.find(".flex.justify-between.items-start").trigger("click");

    expect(button(wrapper, "Serve").classes()).not.toContain("hidden");
  });
});

describe("live updates on the kitchen screen", () => {
  it("asks for the open unit and listens on the branch returned for it", async () => {
    api.listeners = {};
    const wrapper = await mountKot([]);

    expect(api.get).toHaveBeenCalledWith("ury.ury.api.ury_kot_display.kot_list", {
      production: "Kitchen",
    });
    expect(Object.keys(api.listeners)).toEqual(
      expect.arrayContaining(["kot_update_URY_Kitchen", "kot_error_URY_Kitchen"])
    );
    wrapper.unmount();
  });
});

describe("ticket age", () => {
  it("counts from the day the ticket was created", async () => {
    const wrapper = await mountKot([]);
    const created = new Date(Date.now() - 50 * 60 * 60 * 1000);
    const pad = (n) => String(n).padStart(2, "0");
    const creation = `${created.getFullYear()}-${pad(created.getMonth() + 1)}-${pad(created.getDate())} ${pad(created.getHours())}:${pad(created.getMinutes())}:${pad(created.getSeconds())}.123456`;

    expect(wrapper.vm.calculateTimeRemaining(creation).label).toBe("50:00");
    wrapper.unmount();
  });
});

describe("changed notes on the kitchen screen", () => {
  beforeEach(() => {
    global.fetch = vi.fn().mockResolvedValue({ json: async () => ({ message: { site_name: "test" } }) });
    vi.spyOn(console, "log").mockImplementation(() => {});
    api.get.mockReset();
  });

  const order = (row, extra = {}) => ({
    ...ticket("New Order", [item("R1", { cancelled_qty: 0, ...row })]),
    ...extra,
  });

  it("marks the dish whose note changed, or was removed", async () => {
    const changed = await mountKot([order({ comments: "NO NUTS", note_changed: 1 })]);
    expect(changed.find('[data-testid="note-changed"]').text()).toBe("Note changed");
    expect(changed.text()).toContain("NO NUTS");

    const removed = await mountKot([order({ comments: "", note_changed: 1 })]);
    expect(removed.find('[data-testid="note-changed"]').text()).toBe("Note removed");
  });

  it("marks a changed order note, and nothing on an untouched ticket", async () => {
    const changed = await mountKot([order({}, { comments: "rush", order_note_changed: 1 })]);
    expect(changed.find('[data-testid="order-note-changed"]').text()).toBe("Order note changed");

    const untouched = await mountKot([order({ comments: "mild" })]);
    expect(untouched.find('[data-testid="note-changed"]').exists()).toBe(false);
    expect(untouched.find('[data-testid="order-note-changed"]').exists()).toBe(false);
  });
});
