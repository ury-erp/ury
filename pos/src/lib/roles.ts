const PRIVILEGED_ROLES = ['URY Manager', 'URY Admin', 'URY Owner', 'System Manager'];

/** True when URY Cashier is held without any management/admin role. */
export const isCashierOnly = (roles?: string[] | null): boolean =>
  Boolean(roles?.includes('URY Cashier')) && !PRIVILEGED_ROLES.some((r) => roles?.includes(r));

/** True when the user effectively holds the URY Cashier role (including dual-role users). */
export const hasPOSCashierRole = (roles?: string[] | null): boolean =>
  Boolean(roles?.includes('URY Cashier'));

