import { useEffect, useMemo, useState } from 'react';
import { call, canCaptainTransfer, canTableTransfer, parseFrappeError } from '@ury/core';
import { showToast } from '@ury/ui';
import { orderTypeLabel } from '../../data/order-types';
import { t } from '../../i18n';
import { isMergedBill, resolvePrintFormat } from '../../lib/invoice-api';
import {
  cancelOrder,
  isLastItemCannotBeRemovedError,
  isOrderTypeNotAllowedError,
  reduceOrderItemQty,
  reprintKot,
  splitBill,
} from '../../lib/order-api';
import { openPrintWindow, printOrder } from '../../lib/print';
import type { Table } from '../../lib/table-api';
import { isCartDirty, usePOSStore } from '../../store/pos-store';
import { useRootStore } from '../../store/root-store';
import { markBillPrinted, requireReprint } from './useBill';
import { refreshCartBill, useTableTransfers } from './useTableActions';

export interface BillTarget {
  name: string;
  status: string;
  invoice_printed?: number | string;
  order_type: string;
  customer?: string;
  mobile_number?: string;
  restaurant_table?: string | null;
  custom_merged_tables?: string | null;
  custom_merged_pos_invoice?: string | null;
  split_total?: number;
  custom_split_group?: string | null;
  custom_split_from?: string | null;
}

/** A saved invoice row, as split and quantity reduction need it. */
export interface BillItem {
  name: string;
  item_name: string;
  qty: number;
  rate: number;
  amount: number;
}

export type SplitResult = Awaited<ReturnType<typeof splitBill>>;

export interface BillActionsOptions {
  items?: BillItem[];
  /** True when this bill is already merged into another one. */
  isSecondaryMerged?: boolean;
  /** The cart holds changes to this bill that the server does not have. */
  unsent?: boolean;
  onPrinted?: () => void | Promise<void>;
  onSplit?: (result: SplitResult) => void | Promise<void>;
  onMerged?: () => void | Promise<void>;
  onCancelled?: () => void | Promise<void>;
  onReduced?: () => void | Promise<void>;
  onTransferred?: () => void | Promise<void>;
}

export interface BillAction<A extends unknown[] = []> {
  allowed: boolean;
  /** Why it is unavailable, already translated. */
  reason?: string;
  run: (...args: A) => void | Promise<void>;
}

export const isOrderEditable = (status: string): boolean =>
  status === 'Draft' || status === 'Unbilled' || status === 'Recently Paid';

export const isSplitBill = (
  order: Pick<BillTarget, 'split_total' | 'custom_split_group' | 'custom_split_from'>,
): boolean =>
  (order.split_total ?? 0) >= 2 || !!order.custom_split_group || !!order.custom_split_from;

/** The first failing rule names the reason. */
const state = (...rules: Array<[boolean, string]>): { allowed: boolean; reason?: string } => {
  const failed = rules.find(([ok]) => !ok);
  return failed ? { allowed: false, reason: t(failed[1]) } : { allowed: true };
};

/** The saved bill in the cart, ready for `useBillActions(bill, options)`. */
export function useCartBill(): { bill: BillTarget | null; items: BillItem[]; unsent: boolean } {
  const store = usePOSStore();
  const saved = store.savedInvoice;
  const items = useMemo<BillItem[]>(
    () => (saved ? store.activeOrders : [])
      .filter(line => line.invoiceItemName)
      .map(line => ({
        name: line.invoiceItemName!,
        item_name: line.name,
        qty: line.quantity,
        rate: line.price,
        amount: line.price * line.quantity,
      })),
    [saved, store.activeOrders],
  );
  const bill: BillTarget | null = saved && {
    name: saved.name,
    status: saved.status,
    invoice_printed: saved.printed ? 1 : 0,
    order_type: saved.orderType,
    customer: saved.customer,
    mobile_number: store.selectedCustomer?.phone,
    restaurant_table: saved.table,
    custom_merged_tables: saved.mergedTables,
    custom_merged_pos_invoice: saved.mergedInvoice,
    custom_split_group: saved.splitGroup,
    custom_split_from: saved.splitFrom,
  };
  return { bill, items, unsent: saved ? isCartDirty(store) : false };
}

export function useBillActions(bill: BillTarget | null | undefined, options: BillActionsOptions = {}) {
  const posStore = usePOSStore();
  const user = useRootStore(root => root.user);
  const { posProfile } = posStore;
  const items = options.items ?? [];
  const name = bill?.name;

  const [cancelOpen, setCancelOpen] = useState(false);
  const [cancelReason, setCancelReason] = useState('');
  const [isCancelling, setCancelling] = useState(false);
  const [hasCancelPermission, setCancelPermission] = useState(false);
  const [splitOpen, setSplitOpen] = useState(false);
  const [mergeOpen, setMergeOpen] = useState(false);
  const [isPrinting, setPrinting] = useState(false);
  const [reducingItemKey, setReducingItemKey] = useState<string | null>(null);

  useEffect(() => {
    if (name) {
      call.get('frappe.client.has_permission', { doctype: 'POS Invoice', docname: name, perm_type: 'cancel' })
        .then((res: { message?: { has_permission?: boolean } }) => {
          setCancelPermission(res?.message?.has_permission === true);
        })
        .catch(() => {
          setCancelPermission(false);
        });
    } else {
      setCancelPermission(false);
    }
  }, [name]);

  const transfers = useTableTransfers({
    branch: posProfile?.branch ?? null,
    onChanged: () => options.onTransferred?.(),
  });

  const idle: [boolean, string] = [!posStore.isPaying, 'errors.payment_in_progress'];
  // Asked again when an action runs: its dialog may have been opened before the payment.
  const refusePaying = (): boolean => {
    const paying = usePOSStore.getState().isPaying;
    if (paying) showToast.error(t('errors.payment_in_progress'));
    return Boolean(paying);
  };
  const exists: [boolean, string] = [Boolean(bill), 'bill_actions.no_bill'];
  const sent: [boolean, string] = [!options.unsent, 'errors.unsent_changes'];
  const editable: [boolean, string] = [Boolean(bill && isOrderEditable(bill.status)), 'errors.bill_not_draft'];
  const merged = Boolean(bill && isMergedBill(bill));
  const unmerged: [boolean, string] = [!merged, 'errors.merged_bill_locked'];
  const printed = String(bill?.invoice_printed);
  const hasTable: [boolean, string] = [Boolean(bill?.restaurant_table), 'bill_actions.no_table'];
  const unprinted: [boolean, string] = [printed !== '1', 'tables.order_already_billed'];

  const printBill = async () => {
    if (!bill || !posProfile || refusePaying()) return;
    // Before any await, or the browser blocks it.
    const printWindow = openPrintWindow(posProfile);
    setPrinting(true);
    try {
      await printOrder({
        orderId: bill.name,
        posProfile,
        printFormat: resolvePrintFormat(bill, posProfile.print_format),
        printWindow,
      });
      markBillPrinted(bill.name);
      showToast.success(t('success.printed'));
      await refreshCartBill(bill.name);
      await options.onPrinted?.();
    } catch (err) {
      showToast.error(t('errors.print_failed', { reason: (err as Error)?.message || String(err) }));
    } finally {
      setPrinting(false);
    }
  };

  const reprint = async () => {
    if (!bill) return;
    try {
      await reprintKot(bill.name);
      showToast.success(t('success.kot_reprinted'));
    } catch (error) {
      console.error('Failed to reprint KOT:', error);
      showToast.error(error instanceof Error ? error.message : 'Failed to reprint KOT.');
    }
  };

  // Errors are left to BillSplitDialog, which shows them.
  const confirmSplit = async (payload: { itemsToMove: Array<{ name: string; qty: number }>; customer?: string }) => {
    if (!bill) return;
    // Thrown, so the split dialog shows it and stays open.
    if (usePOSStore.getState().isPaying) throw new Error(t('errors.payment_in_progress'));
    const result = await splitBill(bill.name, payload.itemsToMove, payload.customer);
    showToast.success(t('bill_split.split_success', { invoice: result.new_invoice }));
    // The customer's copy no longer matches the bill.
    if (String(bill.invoice_printed) === '1') requireReprint(bill.name);
    await refreshCartBill(bill.name);
    await options.onSplit?.(result);
  };

  const confirmMerge = async () => {
    if (!bill) return;
    await refreshCartBill(bill.name);
    await options.onMerged?.();
  };

  const confirmCancel = async () => {
    if (!bill || refusePaying()) return;
    if (!cancelReason.trim()) {
      showToast.error(t('errors.enter_cancel_reason'));
      return;
    }
    setCancelling(true);
    try {
      await cancelOrder(bill.name, cancelReason);
      showToast.success(t('success.order_cancelled'));
      setCancelOpen(false);
      setCancelReason('');
      await refreshCartBill(bill.name);
      await options.onCancelled?.();
    } catch (err) {
      showToast.error(parseFrappeError(err, t('errors.failed_cancel_order')));
    } finally {
      setCancelling(false);
    }
  };

  // Reduces a saved/printed order's line by 1 (or removes it at qty 1); the server
  // raises the cancel-KOT and only allows it for the profile's listed order types.
  const reduce = async (item: Pick<BillItem, 'name' | 'item_name' | 'qty'>) => {
    if (!bill || refusePaying()) return;
    setReducingItemKey(item.name);
    try {
      // `item.name` is the POS Invoice Item row name, never a locally derived key.
      const newQty = Math.max(0, Math.round((item.qty - 1) * 1000) / 1000);
      const result = await reduceOrderItemQty(bill.name, item.name, newQty);
      requireReprint(bill.name);
      const kotNames = result.cancel_kot_names?.length ? result.cancel_kot_names.join(', ') : null;
      showToast.success(
        newQty === 0
          ? `${item.item_name} removed from the order. Cancel-KOT ${kotNames || 'generated'} sent to kitchen.`
          : `${item.item_name} reduced to qty ${newQty}. Cancel-KOT ${kotNames || 'generated'} sent to kitchen.`
      );
      await refreshCartBill(bill.name);
      await options.onReduced?.();
    } catch (err) {
      const parsedMessage = parseFrappeError(err) || (err instanceof Error ? err.message : null);
      if (isOrderTypeNotAllowedError(parsedMessage)) {
        showToast.error(t('orders.qty_reduction_not_allowed', { order_type: orderTypeLabel(bill.order_type) }));
      } else if (isLastItemCannotBeRemovedError(parsedMessage)) {
        showToast.error(t('orders.last_item_cannot_remove'));
      } else {
        showToast.error(parsedMessage || 'Failed to reduce item quantity.');
      }
    } finally {
      setReducingItemKey(null);
    }
  };

  const splittable = items.length >= 2 || items.some(item => item.qty > 1);
  const tableOf = () => ({ name: bill!.restaurant_table! }) as Table;

  return {
    bill: bill ?? null,
    items,

    print: {
      ...state(idle, exists, sent, [Boolean(posProfile), 'errors.pos_profile_not_found']),
      run: printBill,
    } as BillAction,
    isPrinting,

    reprintKot: {
      ...state(idle, exists, [Boolean(posProfile?.enable_kot_reprint), 'bill_actions.no_reprint_printer']),
      run: reprint,
    } as BillAction,

    split: {
      ...state(
        idle, exists, sent, editable,
        [splittable, 'bill_actions.nothing_to_split'],
        // The doc status of an open bill is always Draft, so the printed flag decides eligibility.
        [printed === '0' || printed === '1', 'bill_actions.nothing_to_split'],
      ),
      run: () => setSplitOpen(true),
    } as BillAction,

    merge: {
      ...state(
        idle, exists, sent, editable,
        [items.length > 0, 'bill_actions.no_items'],
        [!merged && !options.isSecondaryMerged, 'bill_actions.already_merged'],
      ),
      run: () => setMergeOpen(true),
    } as BillAction,

    cancel: {
      ...state(idle, exists, editable, [hasCancelPermission, 'bill_actions.no_cancel_permission']),
      run: () => setCancelOpen(true),
    } as BillAction,

    reduceQty: {
      ...state(
        idle, exists, sent, editable, unmerged,
        [printed === '1', 'bill_actions.reduce_after_print'],
      ),
      run: reduce,
    } as BillAction<[Pick<BillItem, 'name' | 'item_name' | 'qty'>]>,
    reducingItemKey,

    transferTable: {
      ...state(
        idle, exists, sent, editable,
        [canTableTransfer(user, posProfile), 'bill_actions.no_transfer_role'],
        hasTable,
        [!bill?.custom_merged_tables, 'tables.transfer_not_for_merged'],
        unprinted,
      ),
      run: () => transfers.open(tableOf()),
    } as BillAction,

    transferCaptain: {
      ...state(
        idle, exists, sent, editable,
        [canCaptainTransfer(user, posProfile), 'bill_actions.no_captain_role'],
        hasTable,
        unprinted,
      ),
      run: () => transfers.openCaptain(bill!.restaurant_table!),
    } as BillAction,

    dialogs: {
      cancel: {
        open: cancelOpen,
        setOpen: setCancelOpen,
        reason: cancelReason,
        setReason: setCancelReason,
        isSubmitting: isCancelling,
        confirm: confirmCancel,
      },
      split: { open: splitOpen, setOpen: setSplitOpen, confirm: confirmSplit },
      merge: { open: mergeOpen, setOpen: setMergeOpen, confirm: confirmMerge },
      transfers,
    },
  };
}

export type BillActions = ReturnType<typeof useBillActions>;
