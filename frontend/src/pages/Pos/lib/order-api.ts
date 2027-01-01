import { call } from '@ury/core';
import { getErrorMessage } from '../../../lib/errorMessage';

export interface POSInvoiceItem {
  name: string;
  item_code: string;
  item_name: string;
  description: string;
  item_group: string;
  image: string;
  qty: number;
  comment: string;
  rate: number;
  amount: number;
  discount_percentage: number;
  discount_amount: number;
}

export interface POSInvoice {
  name: string;
  title: string;
  customer: string;
  customer_name: string;
  mobile_number: string;
  customer_group: string;
  territory: string;
  posting_date: string;
  posting_time: string;
  order_type: string;
  restaurant_table: string;
  custom_merged_tables?: string | null;
  custom_restaurant_room: string;
  status: string;
  total: number;
  grand_total: number;
  rounded_total: number;
  items: POSInvoiceItem[];
  custom_merged_pos_invoice?: string | null;
  custom_merged_total?: number | null;
  waiter?: string;
  invoice_printed?: number;
  docstatus?: number;
  no_of_pax?: number;
  custom_comments?: string | null;
  modified?: string;
  /** Dishes of this send that are on the bill but reached no kitchen unit. */
  items_not_sent_to_kitchen?: string[];
}

export interface TableOrder {
  message: POSInvoice | null;
  /** The server's reason for refusing to show this table's order. */
  error?: string;
}

/**
 * Fetches the current active order/invoice for a table if any exists
 * @param table_no The table number to fetch the order for
 * @returns The order details and customer information if an active order exists
 */
export async function getTableOrder(table_no: string): Promise<TableOrder> {
  const { call } = await import('@ury/core');
  try {
    const res = await call.get('ury.ury.doctype.ury_order.ury_order.get_order_invoice', { 
      table: table_no
    });
    return res as TableOrder;
  } catch (error) {
    console.error('Error fetching table order:', error);
    const refused = (error as { httpStatus?: number })?.httpStatus === 403;
    return { message: null, error: (refused && getErrorMessage(error, '')) || undefined };
  }
} 

export interface SyncOrderRequest {
  table?: string;
  customer?: string;
  items: Array<{
    item: string;
    item_name: string;
    rate: number;
    qty: number;
    comment?: string;
  }>;
  no_of_pax: number;
  mode_of_payment?: string;
  cashier?: string;
  owner?: string;
  waiter?: string;
  pos_profile: string;
  invoice: string | null;
  aggregator_id?: string | null;
  order_type: string;
  last_invoice: string | null;
  last_modified_time?: string;
  comments?: string | null;
  room?: string;
  /**
   * One id per send. The server returns the first result for a repeated id, so a
   * retry after a lost response does not create a second invoice.
   */
  request_id?: string;
}

/**
 * sync_order returns the synced POS Invoice on success, or `{ status: 'Failure' }`
 * when the backend rejects the write (e.g. stale last_modified_time, table already
 * occupied, or an already-billed invoice).
 */
export type SyncOrderResponse = POSInvoice | { status: 'Failure' };

export const syncOrder = async (data: SyncOrderRequest) => {
  return call.post('ury.ury.doctype.ury_order.ury_order.sync_order', data) as Promise<{ message: SyncOrderResponse }>;
};

export interface SplitBillItemMove {
  name: string;
  qty: number;
}

export interface SplitBillResponse {
  source_invoice: string;
  new_invoice: string;
}

export async function splitBill(
  sourceInvoice: string,
  itemsToMove: SplitBillItemMove[],
  customer?: string | null
): Promise<SplitBillResponse> {
  const res = await call.post('ury.ury.doctype.ury_order.ury_order.split_bill', {
    source_invoice: sourceInvoice,
    items_to_move: itemsToMove,
    customer: customer || undefined,
  });
  return res.message as SplitBillResponse;
}

export async function tableTransfer(
  table: string,
  newTable: string,
  invoice: string
): Promise<void> {
  await call.post('ury.ury.doctype.ury_order.ury_order.table_transfer', {
    table,
    newTable,
    invoice,
  });
}

export async function captainTransfer(
  currentCaptain: string,
  newCaptain: string,
  invoice: string
): Promise<void> {
  await call.post('ury.ury.doctype.ury_order.ury_order.captain_transfer', {
    currentCaptain,
    newCaptain,
    invoice,
  });
}

/**
 * Reprints the KOT for an invoice via the hardened `reprint_kot` endpoint
 * (`ury/ury/api/ury_kot_reprint.py`), which already enforces branch and
 * Captain-ownership/elevated-access authorization server-side — this is a
 * thin wrapper only, no reprint logic lives on the frontend.
 *
 * Routing is per printer row (production unit, room or POS Profile). The
 * endpoint returns "Success", or a "Failure: ..." string when no printer is
 * configured or every print failed; both that and a server error reject with
 * a readable `Error`, so callers only need try/catch.
 */
export async function reprintKot(invoiceNumber: string): Promise<void> {
  let response: unknown;
  try {
    response = await call.post('ury.ury.api.ury_kot_reprint.reprint_kot', {
      invoice_number: invoiceNumber,
    });
  } catch (error) {
    throw new Error(reprintErrorMessage(error));
  }

  const message =
    typeof response === 'string' ? response : (response as { message?: unknown } | null)?.message;
  if (typeof message === 'string' && message.startsWith('Failure')) {
    throw new Error(message.replace(/^Failure:\s*/, ''));
  }
}

function reprintErrorMessage(error: unknown): string {
  const fallback = 'Failed to reprint KOT.';
  if (error && typeof error === 'object') {
    const serverMessages = (error as { _server_messages?: unknown })._server_messages;
    if (typeof serverMessages === 'string') {
      try {
        const messages = JSON.parse(serverMessages);
        const first = typeof messages[0] === 'string' ? JSON.parse(messages[0]) : messages[0];
        if (first?.message) return String(first.message).replace(/<[^>]*>?/gm, '').trim();
      } catch {
        // fall through to the generic message
      }
    }
    const message = (error as { message?: unknown }).message;
    if (typeof message === 'string' && message) return message;
  }
  return fallback;
}

/**
 * Cancels an order/invoice with the provided reason
 * @param invoice_id The invoice ID to cancel
 * @param reason The reason for cancellation
 */
export async function cancelOrder(invoice_id: string, reason: string): Promise<void> {
  await call.post('ury.ury.doctype.ury_order.ury_order.cancel_order', {
    invoice_id,
    reason,
  });
}

export interface CaptainTransferCandidate {
  name: string;
  full_name: string;
}

/**
 * Users the current order can be handed to: enabled users on the session
 * user's branch with URY Cashier, URY Captain or URY Manager.
 * captain_transfer() re-checks eligibility on submit.
 */
export const getCaptainTransferCandidates = async (opts?: {
  search?: string;
  exclude?: string;
  limit?: number;
}): Promise<CaptainTransferCandidate[]> => {
  const response = await call.get<{ message: CaptainTransferCandidate[] }>(
    'ury.ury.doctype.ury_order.ury_order.get_captain_transfer_candidates',
    {
      search: opts?.search ?? '',
      exclude: opts?.exclude ?? '',
      limit: opts?.limit ?? 20,
    }
  );
  return response.message ?? [];
};
