/** Roles that may open Wastage and Stock Correction. The server checks the
 * DocType permissions and the department on every call, so this only decides
 * what the app shows. */
export const STOCK_ENTRY_ROLES = [
  'URY Department Head',
  'URY Manager',
  'Production Manager',
  'Stock Manager',
  'System Manager',
  'Administrator',
];

export function hasStockEntryRole(roles: string[]): boolean {
  return roles.some((role) => STOCK_ENTRY_ROLES.includes(role));
}
