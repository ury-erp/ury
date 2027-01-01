import { beforeEach, describe, expect, it, vi } from "vitest";

const getDocListMock = vi.fn();

vi.mock("@ury/core", async () => {
  const actual = await vi.importActual<typeof import("@ury/core")>("@ury/core");
  return {
    ...actual,
    db: {
      ...actual.db,
      getDocList: (...args: unknown[]) => getDocListMock(...args),
    },
    call: { ...actual.call, get: async () => ({ message: [{ name: "Hall A" }] }) },
  };
});

import { getVacantTablesForBranch, type Table } from "./table-api";

const row = (name: string, room = "Hall A", extra?: Partial<Table>): Table => ({
  name,
  occupied: 0,
  latest_invoice_time: null,
  is_take_away: 0,
  restaurant_room: room,
  table_shape: "Square",
  ...extra,
});

describe("getVacantTablesForBranch (transfer destinations)", () => {
  beforeEach(() => {
    vi.resetAllMocks();
  });

  it("sorts destination names naturally within a room (T1 < T2 < T10)", async () => {
    getDocListMock.mockResolvedValue([row("T10"), row("T2"), row("T1")]);

    const tables = await getVacantTablesForBranch("Branch 1");

    expect(tables.map((t) => t.name)).toEqual(["T1", "T2", "T10"]);
  });

  it("sorts takeaway destination names naturally (Takeaway1 < Takeaway2 < Takeaway10)", async () => {
    getDocListMock.mockResolvedValue([
      row("Takeaway10"),
      row("Takeaway2"),
      row("Takeaway1"),
    ]);

    const tables = await getVacantTablesForBranch("Branch 1");

    expect(tables.map((t) => t.name)).toEqual(["Takeaway1", "Takeaway2", "Takeaway10"]);
  });

  it("compares every numeric section in destination names (A1B2 < A1B10 < A2B1 < A10B1)", async () => {
    getDocListMock.mockResolvedValue([
      row("A1B10"),
      row("A10B1"),
      row("A1B2"),
      row("A2B1"),
    ]);

    const tables = await getVacantTablesForBranch("Branch 1");

    expect(tables.map((t) => t.name)).toEqual(["A1B2", "A1B10", "A2B1", "A10B1"]);
  });

  it("groups destinations by room before comparing names", async () => {
    getDocListMock.mockResolvedValue([
      row("T1", "Hall B"),
      row("T10", "Hall A"),
      row("T2", "Hall A"),
    ]);

    const tables = await getVacantTablesForBranch("Branch 1");

    expect(tables.map((t) => [t.restaurant_room, t.name])).toEqual([
      ["Hall A", "T2"],
      ["Hall A", "T10"],
      ["Hall B", "T1"],
    ]);
  });

  it("excludes the source table when excludeTable is given", async () => {
    getDocListMock.mockResolvedValue([row("T10"), row("T2"), row("T1")]);

    const tables = await getVacantTablesForBranch("Branch 1", "T2");

    expect(tables.map((t) => t.name)).toEqual(["T1", "T10"]);
  });

  it("requests the disabled field so disabled tables can be excluded", async () => {
    getDocListMock.mockResolvedValue([row("T1")]);

    await getVacantTablesForBranch("Branch 1");

    expect(getDocListMock).toHaveBeenCalledWith(
      "URY Table",
      expect.objectContaining({
        fields: expect.arrayContaining(["disabled"]),
      })
    );
  });

  it("strictly excludes disabled tables from transfer destinations", async () => {
    getDocListMock.mockResolvedValue([
      row("T1"),
      row("T2", "Hall A", { disabled: 1 }),
      row("T3", "Hall B", { disabled: 1 }),
    ]);

    const tables = await getVacantTablesForBranch("Branch 1");

    expect(tables.map((t) => t.name)).toEqual(["T1"]);
  });

  it("excludes disabled tables even when they match the excludeTable argument", async () => {
    getDocListMock.mockResolvedValue([row("T1"), row("T2", "Hall A", { disabled: 1 })]);

    const tables = await getVacantTablesForBranch("Branch 1", "T2");

    expect(tables.map((t) => t.name)).toEqual(["T1"]);
  });

  it("treats a missing disabled field as enabled (pre-migration sites)", async () => {
    getDocListMock.mockResolvedValue([row("T1"), row("T2")]);

    const tables = await getVacantTablesForBranch("Branch 1");

    expect(tables.map((t) => t.name)).toEqual(["T1", "T2"]);
  });
});
