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
  };
});

import { getTableCount } from "./table-api";

const row = (name: string, occupied: number, disabled?: number) => ({
  name,
  occupied,
  ...(disabled === undefined ? {} : { disabled }),
});

describe("getTableCount (room badges match the operational floor grid)", () => {
  beforeEach(() => {
    vi.resetAllMocks();
  });

  it("requests name/occupied/disabled for the room", async () => {
    getDocListMock.mockResolvedValue([]);

    await getTableCount("Hall A", "Branch 1");

    expect(getDocListMock).toHaveBeenCalledWith(
      "URY Table",
      expect.objectContaining({
        fields: expect.arrayContaining(["occupied", "disabled"]),
        filters: [
          ["restaurant_room", "=", "Hall A"],
          ["branch", "=", "Branch 1"],
        ],
      })
    );
  });

  it("counts free and occupied tables when none are disabled", async () => {
    getDocListMock.mockResolvedValue([row("T1", 0), row("T2", 1)]);

    await expect(getTableCount("Hall A")).resolves.toBe(2);
  });

  it("excludes disabled free tables but keeps disabled occupied tables", async () => {
    getDocListMock.mockResolvedValue([
      row("T1", 0),
      row("T2", 0, 1),
      row("T3", 1, 1),
    ]);

    await expect(getTableCount("Hall A")).resolves.toBe(2);
  });

  it("treats a missing disabled field as enabled (pre-migration sites)", async () => {
    getDocListMock.mockResolvedValue([row("T1", 0), row("T2", 0)]);

    await expect(getTableCount("Hall A")).resolves.toBe(2);
  });

  it("returns zero for an empty room", async () => {
    getDocListMock.mockResolvedValue([]);

    await expect(getTableCount("Hall A")).resolves.toBe(0);
  });
});
