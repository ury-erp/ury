import { DOCTYPES } from '../data/doctypes';
import { call, db } from '@ury/core';
import type { DefaultCustomerEntry } from '@ury/core/default-customer';

// Limited fields response
export interface PosProfileLimited {
  pos_profile: string;
  branch: string;
  company: string;
  country?: string;
  waiter: string;
  warehouse: string;
  cashier: string;
  print_format: string | null;
  qz_print: number;
  qz_host: string | null;
  printer: string | null;
  print_type: string;
  tableAttention: number;
  paid_limit: number;
  disable_rounded_total: number;
  enable_discount: number;
  multiple_cashier: number;
  owner: string;
  edit_order_type?: number;
  /** Computed server-side from printer rows opted in to KOT reprint. */
  enable_kot_reprint?: number;
  custom_invoice_warning_time?: number;
  enable_payment_without_printing?: number;
  custom_enable_payment_without_printing?: number;
  custom_disable_print_status_tracking?: number | boolean;
  custom_disable_cart_kot_status?: number | boolean;
  show_image?: number;
  custom_pos_mode?: string;
  custom_allow_pos_mode_change?: number;
  /** JSON string written by save_pos_tile_layout. */
  custom_pos_tile_layout?: string | null;
  custom_enable_cash_drawer?: number;
}

export interface PosProfileLimitedResponse {
  message: PosProfileLimited;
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

// Full POS Profile response
export interface PosProfileFull {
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
  role_allowed_for_table_transfer?: RolePermission[];
  paid_limit?: number;
  /** Per-order-type default customer (POS Profile "Order Type Default Customers"), keyed by order type. */
  order_type_customer_map?: Record<string, DefaultCustomerEntry>;
  /** Profile-level default customer, or null. */
  default_customer?: DefaultCustomerEntry | null;
  enable_payment_without_printing?: number;
  custom_enable_payment_without_printing?: number;
  show_image?: number;
}

// Combined POS Profile with both limited and full fields
export interface PosProfileCombined extends PosProfileFull {
  // Add limited fields that don't exist in full profile
  waiter: string;
  cashier: string;
  print_format: string | null;
  qz_print: number;
  qz_host: string | null;
  printer: string | null;
  print_type: string;
  tableAttention: number;
  paid_limit: number;
  disable_rounded_total: number;
  enable_discount: number;
  multiple_cashier: number;
  edit_order_type?: number;
  /** Computed server-side from printer rows opted in to KOT reprint. */
  enable_kot_reprint?: number;
  view_all_status?: number;
  custom_daily_pos_close?: number;
  custom_invoice_warning_time?: number;
  enable_payment_without_printing?: number;
  custom_enable_payment_without_printing?: number;
  custom_disable_print_status_tracking?: number | boolean;
  custom_disable_cart_kot_status?: number | boolean;
  show_image?: number;
  custom_pos_mode?: string;
  custom_allow_pos_mode_change?: number;
  /** JSON string written by save_pos_tile_layout. */
  custom_pos_tile_layout?: string | null;
  custom_enable_cash_drawer?: number;
}

export interface Currency {
  name: string;
  symbol: string;
  fraction: string;
  fraction_units: number;
  smallest_currency_fraction_value: number;
  number_format: string;
}

export interface PosProfileFullResponse {
  message: PosProfileFull;
}

export async function getPosProfileLimitedFields(): Promise<PosProfileLimited> {
  const res = await call.get('ury.ury_pos.api.getPosProfile');
  return res.message;
}

export async function getPosProfileFull(posProfileName: string): Promise<PosProfileFull> {
  // Cashier/Captain roles lack doctype-level read permission on POS Profile,
  // so a raw `/api/resource/POS Profile/<name>` fetch (db.getDoc) 403s for
  // them. Use the whitelisted server method instead, which reads the doc
  // server-side and returns only the fields the frontend needs.
  const res = await call.get('ury.ury_pos.api.getPosProfileFull', { pos_profile: posProfileName });
  return res.message;
}

export async function getCombinedPosProfile(): Promise<PosProfileCombined> {
  // Get limited fields first
  const limitedProfile = await getPosProfileLimitedFields();
  console.log('limitedProfile', limitedProfile);
  
  // Get full profile using the pos_profile name from limited profile
  const fullProfile = await getPosProfileFull(limitedProfile.pos_profile);

  const enablePaymentWithoutPrinting = Number(
    limitedProfile.enable_payment_without_printing ??
    (limitedProfile as any).custom_enable_payment_without_printing ??
    fullProfile.enable_payment_without_printing ??
    fullProfile.custom_enable_payment_without_printing ??
    0
  );
  
  // Merge both profiles
  const combinedProfile: PosProfileCombined = {
    ...fullProfile,
    country: fullProfile.country || limitedProfile.country || '',
    owner: limitedProfile.owner,
    waiter: limitedProfile.waiter,
    cashier: limitedProfile.cashier,
    print_format: limitedProfile.print_format,
    qz_print: limitedProfile.qz_print,
    qz_host: limitedProfile.qz_host,
    printer: limitedProfile.printer,
    print_type: limitedProfile.print_type,
    tableAttention: limitedProfile.tableAttention,
    paid_limit: limitedProfile.paid_limit,
    disable_rounded_total: limitedProfile.disable_rounded_total,
    enable_discount: limitedProfile.enable_discount,
    multiple_cashier: limitedProfile.multiple_cashier,
    edit_order_type: limitedProfile.edit_order_type,
    enable_kot_reprint: limitedProfile.enable_kot_reprint,
    custom_invoice_warning_time: limitedProfile.custom_invoice_warning_time ?? 0,
    enable_payment_without_printing: enablePaymentWithoutPrinting,
    custom_enable_payment_without_printing: enablePaymentWithoutPrinting,
    custom_disable_print_status_tracking: limitedProfile.custom_disable_print_status_tracking ?? 0,
    custom_disable_cart_kot_status: limitedProfile.custom_disable_cart_kot_status ?? 0,
    show_image: limitedProfile.show_image ?? fullProfile.show_image ?? 0,
    custom_pos_mode: limitedProfile.custom_pos_mode || 'Standard',
    custom_allow_pos_mode_change: Number(limitedProfile.custom_allow_pos_mode_change ?? 0),
    custom_pos_tile_layout: limitedProfile.custom_pos_tile_layout ?? null,
    custom_enable_cash_drawer: Number(limitedProfile.custom_enable_cash_drawer ?? 0),
  };

  return combinedProfile;
}

export async function getCurrencyInfo(currencyCode: string): Promise<Currency> {
  const doc = await db.getDoc(DOCTYPES.CURRENCY, currencyCode);
  return doc;
}