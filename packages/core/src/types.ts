export interface User {
  name: string;
  roles: string[];
  full_name?: string;
}

interface RolePermission {
  name: string;
  owner: string;
  creation: string;
  modified: string;
  modified_by: string;
  docstatus: number;
  idx: number;
  role: string;
  parent: string;
  parentfield: string;
  parenttype: string;
  doctype: string;
}

export interface PosProfileCombined {
  name: string;
  owner: string;
  creation: string;
  modified: string;
  modified_by: string;
  docstatus: number;
  idx: number;
  company: string;
  customer: string | null;
  country: string;
  disabled: number;
  warehouse: string;
  campaign: string | null;
  company_address: string | null;
  /** @deprecated alias of branch */
  restaurant?: string;
  branch: string;
  currency: string;
  role_allowed_for_billing: RolePermission[];
  role_restricted_for_table_order?: RolePermission[];
  /** Roles that must not see grand/net total and expected amounts (POS Profile config). */
  role_masked_for_amounts?: RolePermission[];
  transfer_role_permissions?: RolePermission[];
  /** Roles allowed to move an order to another table (POS Profile config). */
  role_allowed_for_table_transfer?: RolePermission[];
  paid_limit?: number;
  waiter: string;
  cashier: string;
  print_format: string | null;
  qz_print: number;
  qz_host: string | null;
  printer: string | null;
  print_type: string;
  tableAttention: number;
  disable_rounded_total: number;
  enable_discount: number;
  multiple_cashier: number;
  edit_order_type?: number;
  view_all_status?: number;
  custom_daily_pos_close?: number;
  remove_items?: number;
  show_image?: number;
  custom_enable_kot_reprint?: number;
  order_type_customer_map?: Record<string, import('./utils/defaultCustomer').DefaultCustomerEntry>;
  default_customer?: import('./utils/defaultCustomer').DefaultCustomerEntry | null;
  enable_payment_without_printing?: number;
  custom_enable_payment_without_printing?: number;
  custom_disable_print_status_tracking?: number | boolean;
}

export const isPrintStatusDisabled = (
  posProfile?: Partial<PosProfileCombined> | null
): boolean => {
  return Boolean(posProfile?.custom_disable_print_status_tracking);
};
