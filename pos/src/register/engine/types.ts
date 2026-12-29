import type { OrderType } from '../../data/order-types';
import type { POSInvoice } from '../../lib/order-api';
import type { OrderItem } from '../../store/pos-store';

export type SendResult = { ok: true; invoice: POSInvoice } | { ok: false };

/** The editable part of an order; the cart is dirty when it differs from the saved one. */
export interface CartSnapshot {
  lines: Array<{ key: string; item: string; qty: number; comment: string }>;
  orderType: OrderType;
  table: string | null;
  customer: string | null;
  pax: number;
  comment: string;
}

/** Server state of the invoice in the cart. Amounts are the server's, never the cart's. */
export interface SavedInvoice {
  name: string;
  orderType: OrderType;
  customer: string;
  table: string | null;
  room: string | null;
  printed: boolean;
  /** Server mark: items changed since the bill was printed. */
  changedAfterPrint?: boolean;
  /** Delivery rider (User). */
  rider?: string | null;
  docstatus: number;
  status: string;
  netTotal: number;
  totalTaxes: number;
  grandTotal: number;
  roundedTotal: number;
  discountPercentage: number;
  discountAmount: number;
  mergedInvoice: string | null;
  mergedTotal: number;
  mergedTables: string | null;
  splitGroup: string | null;
  splitFrom: string | null;
  modified: string | null;
  snapshot: CartSnapshot;
}

/** The bill a payment is taken for. */
export interface PayTarget {
  invoice: string;
  customer: string;
  table: string | null;
  tableLabel?: string | null;
  grandTotal: number;
  roundedTotal: number;
  discountPercentage?: number;
  discountAmount?: number;
  printed: boolean;
  mergedInvoice: string | null;
}

export interface OrderTypeSwitch {
  /** True when the new order type is already in the store. */
  applied: boolean;
  /** Lines that are not on the new menu; nothing changes until `confirm` is called. */
  removed: OrderItem[];
  /** 'locked': order type edit is off; 'merged': merged bill; 'superseded': the order changed meanwhile. */
  blocked?: 'locked' | 'merged' | 'menu_failed' | 'superseded';
  /** Applies the switch without the removed lines. False when it no longer applies. */
  confirm: () => boolean;
}
