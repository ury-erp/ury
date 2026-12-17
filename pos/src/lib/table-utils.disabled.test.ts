import { describe, expect, it } from "vitest";

import {
  filterOperationalTables,
  isOperationalTableVisible,
  isTableDisabled,
} from "./table-utils";
import type { Table } from "./table-api";

const table = (name: string, occupied: number, disabled?: number): Table => ({
  name,
  occupied,
  latest_invoice_time: null,
  is_take_away: 0,
  restaurant_room: "Hall A",
  table_shape: "Square",
  ...(disabled === undefined ? {} : { disabled }),
});

describe("table disabled visibility (operational floor grids)", () => {
  it("isTableDisabled is true only for disabled === 1", () => {
    expect(isTableDisabled(table("T1", 0, 1))).toBe(true);
    expect(isTableDisabled(table("T1", 0, 0))).toBe(false);
    expect(isTableDisabled(table("T1", 1, 1))).toBe(true);
    // Rows fetched before the field existed carry no value -> operational.
    expect(isTableDisabled(table("T1", 0))).toBe(false);
    expect(isTableDisabled(table("T1", 0, null as unknown as number))).toBe(false);
  });

  it("hides a disabled table only while it is free", () => {
    expect(isOperationalTableVisible(table("T1", 0, 1))).toBe(false);
    expect(isOperationalTableVisible(table("T1", 0, 0))).toBe(true);
    expect(isOperationalTableVisible(table("T1", 1, 1))).toBe(true);
    expect(isOperationalTableVisible(table("T1", 0))).toBe(true);
  });

  it("filterOperationalTables keeps disabled occupied tables for settlement", () => {
    const enabled = table("T1", 0, 0);
    const disabledFree = table("T2", 0, 1);
    const disabledOccupied = table("T3", 1, 1);

    expect(filterOperationalTables([enabled, disabledFree, disabledOccupied])).toEqual([
      enabled,
      disabledOccupied,
    ]);
  });
});
