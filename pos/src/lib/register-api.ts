import { call } from '@ury/core';

export type TileType = 'course' | 'item' | 'action';
export type TileSize = '1x1' | '2x1' | '2x2';
export type TileColor =
  | 'slate' | 'red' | 'orange' | 'amber' | 'green' | 'teal' | 'blue' | 'violet' | 'pink';

export interface LayoutTile {
  type: TileType;
  id: string;
  size: TileSize;
  color?: TileColor;
}

export interface TileLayout {
  version: 1;
  tiles: LayoutTile[];
  courseOrder: string[];
}

export interface PreviewItem {
  item: string;
  item_name: string;
  qty: number;
  comment?: string;
  reservation_line_key?: string;
}

export interface PreviewRequest {
  pos_profile: string;
  items: PreviewItem[];
  order_type: string;
  customer?: string;
  table?: string;
  room?: string;
  aggregator_id?: string;
}

export interface PreviewTotals {
  net_total: number;
  taxes: Array<{ description: string; amount: number }>;
  total_taxes: number;
  grand_total: number;
  rounded_total: number;
}

export interface DiscountPreview {
  discount_amount: number;
  net_total: number;
  total_taxes: number;
  grand_total: number;
  rounded_total: number;
}

export interface DeliveryRider {
  name: string;
  full_name?: string;
}

export interface LoyaltyInfo {
  loyalty_program: string | null;
  points: number;
  conversion_factor: number;
  max_redeemable_points: number;
  max_redeemable_amount: number;
}

const BASE = 'ury.ury.api.pos_register';

export const previewOrderTotals = async (request: PreviewRequest): Promise<PreviewTotals> => {
  const res = await call.post<{ message: PreviewTotals }>(`${BASE}.preview_order_totals`, request);
  return res.message;
};

/** What settlement would charge with this discount; 0 means no discount. Writes nothing. */
export const previewBillDiscount = async (
  invoice: string,
  discountType: 'percentage' | 'amount',
  discountValue: number
): Promise<DiscountPreview> => {
  const res = await call.post<{ message: DiscountPreview }>(`${BASE}.preview_bill_discount`, {
    invoice,
    discount_type: discountType,
    discount_value: discountValue,
  });
  return res.message;
};

export const saveTileLayout = async (posProfile: string, layout: TileLayout): Promise<TileLayout> => {
  const res = await call.post<{ message: TileLayout }>(`${BASE}.save_pos_tile_layout`, {
    pos_profile: posProfile,
    layout,
  });
  return res.message;
};

/** An empty rider clears the assignment. Draft Delivery bills only. */
export const setDeliveryRider = async (invoice: string, rider: string | null): Promise<void> => {
  await call.post(`${BASE}.set_delivery_rider`, { invoice, rider: rider || '' });
};

export const getDeliveryRiders = async (): Promise<DeliveryRider[]> => {
  const res = await call.get<{ message: DeliveryRider[] }>(`${BASE}.get_delivery_riders`);
  return res.message;
};

/** Riders who have an open bill. */
export const getOpenBillRiders = async (): Promise<DeliveryRider[]> => {
  const res = await call.get<{ message: DeliveryRider[] }>(`${BASE}.get_open_bill_riders`);
  return res.message;
};

/** `invoiceTotal` caps the redeemable points at what the bill can take. */
export const getLoyaltyInfo = async (
  customer: string,
  company: string,
  invoiceTotal?: number
): Promise<LoyaltyInfo> => {
  const res = await call.get<{ message: LoyaltyInfo }>(`${BASE}.get_loyalty_info`, {
    customer,
    company,
    invoice_total: invoiceTotal,
  });
  return res.message;
};
