import { describe, expect, it } from "vitest";
import {
  formatMergedTableLabel,
  formatMergedTableLabelFromGroup,
  getMergeGroupMembers,
  getTableRenderGroups,
  sortTablesByMergeGroups,
} from "./table-utils";
import type { Table } from "./table-api";

const base = {
  latest_invoice_time: null,
  is_take_away: 0,
  restaurant_room: "A",
  table_shape: "Square" as const,
};

const freeTable = (name: string, extra?: Partial<Table>): Table => ({
  ...base,
  name,
  occupied: 0,
  ...extra,
});

describe("natural table-name ordering", () => {
  it("orders free tables naturally (T1 < T2 < T10)", () => {
    const tables = ["T10", "T2", "T1"].map((name) => freeTable(name));
    expect(sortTablesByMergeGroups(tables).map((t) => t.name)).toEqual(["T1", "T2", "T10"]);
  });

  it("orders takeaway tables naturally (Takeaway1 < Takeaway2 < Takeaway10)", () => {
    const tables = ["Takeaway10", "Takeaway2", "Takeaway1"].map((name) => freeTable(name));
    expect(sortTablesByMergeGroups(tables).map((t) => t.name)).toEqual([
      "Takeaway1",
      "Takeaway2",
      "Takeaway10",
    ]);
  });

  it("compares every numeric section, not just the first (A1B2 < A1B10 < A2B1 < A10B1)", () => {
    const tables = ["A1B10", "A10B1", "A1B2", "A2B1"].map((name) => freeTable(name));
    expect(sortTablesByMergeGroups(tables).map((t) => t.name)).toEqual([
      "A1B2",
      "A1B10",
      "A2B1",
      "A10B1",
    ]);
  });

  it("orders case-insensitively and breaks case-only ties deterministically", () => {
    const tables = ["t2", "T10", "t1", "T1"].map((name) => freeTable(name));
    // 'T1' vs 't1' is a collator tie under sensitivity 'base'; the code-unit
    // tie-break puts 'T1' first. 't2' precedes 'T10' numerically regardless of case.
    expect(sortTablesByMergeGroups(tables).map((t) => t.name)).toEqual(["T1", "t1", "t2", "T10"]);
  });

  it("sorts empty names first without throwing", () => {
    const tables = ["T2", "", "T10"].map((name) => freeTable(name));
    expect(sortTablesByMergeGroups(tables).map((t) => t.name)).toEqual(["", "T2", "T10"]);
  });

  it("orders merge-cluster members naturally", () => {
    const tables = [
      freeTable("T1", { merged_with: "T10, T3" }),
      freeTable("T10"),
      freeTable("T3"),
    ];
    expect(getMergeGroupMembers(tables[0], tables)).toEqual(["T1", "T3", "T10"]);
  });

  it("orders merge clusters by first member naturally (T2 cluster before T10)", () => {
    const tables = [
      freeTable("T10"),
      freeTable("T2", { merged_with: "T3" }),
      freeTable("T3", { merged_with: "T2" }),
    ];
    const groups = getTableRenderGroups(tables).map((group) => group.map((t) => t.name));
    expect(groups).toEqual([["T2", "T3"], ["T10"]]);
    expect(sortTablesByMergeGroups(tables).map((t) => t.name)).toEqual(["T2", "T3", "T10"]);
  });

  it("builds merged labels with naturally ordered partners", () => {
    expect(formatMergedTableLabel("T1", "T10, T2")).toBe("T1 + T2 + T10");
  });

  it("builds merged labels from a group in natural order", () => {
    expect(formatMergedTableLabelFromGroup(["T10", "T2", "T1"])).toBe("T1 + T2 + T10");
    expect(formatMergedTableLabelFromGroup([])).toBe("");
  });
});
