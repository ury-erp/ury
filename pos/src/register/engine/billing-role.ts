import type { PosProfileCombined } from '../../lib/pos-profile-api';

const BILLING_BYPASS = ['System Manager', 'Administrator'];

/** Whether the user may take payment. A profile without billing roles lets everyone. */
export function canBill(
  posProfile: Pick<PosProfileCombined, 'role_allowed_for_billing'> | null | undefined,
  userRoles: string[] | null | undefined,
  userName?: string | null,
): boolean {
  const billingRoles = posProfile?.role_allowed_for_billing?.map(row => row.role) || [];
  return billingRoles.length === 0
    || userName === 'Administrator'
    || Boolean(userRoles?.some(role => billingRoles.includes(role) || BILLING_BYPASS.includes(role)));
}
