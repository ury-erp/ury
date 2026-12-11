import { describe, expect, it } from "vitest";
import { hasPOSCashierRole, isCashierOnly } from "./roles";

describe("isCashierOnly", () => {
  it.each([
    [["URY Cashier"], true],
    [["URY Cashier", "Desk User", "All"], true],
    [["URY Cashier", "URY Manager"], false],
    [["URY Cashier", "URY Admin"], false],
    [["URY Cashier", "URY Owner"], false],
    [["URY Cashier", "System Manager"], false],
    [["URY Manager"], false],
    [["System Manager"], false],
    [[], false],
    [undefined, false],
  ])("%j -> %s", (roles, expected) => {
    expect(isCashierOnly(roles as string[] | undefined)).toBe(expected);
  });
});

describe("hasPOSCashierRole", () => {
  it.each([
    [["URY Cashier"], true],
    [["URY Cashier", "Desk User", "All"], true],
    [["URY Cashier", "URY Manager"], true],
    [["URY Cashier", "URY Admin"], true],
    [["URY Cashier", "URY Owner"], true],
    [["URY Cashier", "System Manager"], true],
    [["URY Manager"], false],
    [["URY Captain"], false],
    [["System Manager"], false],
    [["Guest"], false],
    [[], false],
    [undefined, false],
    [null, false],
  ])("%j -> %s", (roles, expected) => {
    expect(hasPOSCashierRole(roles as string[] | undefined | null)).toBe(expected);
  });
});
