import React, { useEffect, useMemo, useRef } from 'react';
import { Clock, User, UserCheck, Receipt, Printer, Pencil, X, GitBranch, GitMerge, Minus } from 'lucide-react';
import { Badge, Button, Card, CardContent, Select, SelectItem } from '@ury/ui';
import { showToast } from '@ury/ui';
import OrderStatusSidebar from '../components/OrderStatusSidebar';
import { useRootStore } from '../store/root-store';
import { formatCurrency, normalizeFrappeTime } from '@ury/core';
import { Spinner } from '@ury/ui';
import { usePOSStore } from '../store/pos-store';
import { useNavigate } from 'react-router-dom';
import PaymentDialog from '../components/PaymentDialog';
import OrderActionsMenu from '../components/OrderActionsMenu';
import SplitGroupPanel from '../components/SplitGroupPanel';
import MergedBillPanel from '../components/MergedBillPanel';
import {
  getOrdersTabForInvoice,
  getSplitGroup,
  getCombinedOrderTotals,
  getOpenBillsForTable,
  isMergedBill,
  mapSplitGroupInvoiceToPOSInvoice,
  type POSInvoice,
  type SplitGroupInvoice,
} from '../lib/invoice-api';
import { parseFrappeError } from '@ury/core';
import { fetchInvoiceByName } from '../lib/order-api';
import { isOrderEditable, isSplitBill, useBillActions, type SplitResult } from '../register/engine/useBillActions';
import { BillActionDialogs } from '../register/engine/components/BillActionDialogs';
import { formatMergedTableLabel } from '../lib/table-utils';
import { t } from '../i18n';
import {
  getPrintWarningState,
  formatFrappeDatetime,
  type PrintWarningInput,
} from '../lib/invoice-print-warning';
import { orderTypeLabel } from '../data/order-types';
import BillRequestStrip from '../components/BillRequestStrip';
import { canBill } from '../register/engine/billing-role';
import { getOpenBillRiders, type DeliveryRider } from '../lib/register-api';

function getOrderTableLabel(order: Pick<POSInvoice, 'restaurant_table' | 'custom_merged_tables'>) {
  if (!order.restaurant_table) return null;
  return formatMergedTableLabel(order.restaurant_table, order.custom_merged_tables);
}

function LinkTag({ icon: Icon, children }: { icon: React.ComponentType<{ className?: string }>; children: React.ReactNode }) {
  return (
    <Badge size="tag" variant="tagAccent">
      <Icon className="h-2.5 w-2.5" />
      {children}
    </Badge>
  );
}

const ALL_RIDERS = '__all__';

function ageLabel(minutes: number) {
  return minutes < 60
    ? t('orders.age_minutes', { minutes })
    : t('orders.age_hours', { hours: Math.floor(minutes / 60), minutes: minutes % 60 });
}

function printStateKey(order: POSInvoice) {
  if (Number(order.custom_bill_changed_after_print)) return 'orders.changed_after_print';
  return Number(order.invoice_printed) === 1 ? 'orders.printed' : 'orders.not_printed';
}

export default function Orders() {
  const { 
    orders,
    orderLoading,
    error,
    selectedStatus,
    pagination,
    selectedOrder,
    selectedOrderItems,
    selectedOrderTaxes,
    selectedOrderLoading,
    selectedOrderError,
    fetchOrders,
    setSelectedStatus,
    riderFilter,
    setRiderFilter,
    goToNextPage,
    goToPreviousPage,
    selectOrder,
    clearSelectedOrder,
    orderSearchQuery,
    statusChosen,
    user
  } = useRootStore();

  const posStore = usePOSStore();
  const mayBill = Boolean(posStore.posProfile && user)
    && canBill(posStore.posProfile, user?.roles, user?.name);
  const isOutstanding = selectedStatus === 'Outstanding';
  const printWarningMinutes = posStore.posProfile?.custom_invoice_warning_time ?? 0;
  const [clockNow, setClockNow] = React.useState(() => Date.now());
  useEffect(() => {
    if (!printWarningMinutes) return;
    const timer = window.setInterval(() => setClockNow(Date.now()), 30_000);
    return () => window.clearInterval(timer);
  }, [printWarningMinutes]);

  const renderPrintWarning = (order: PrintWarningInput) => {
    const warning = getPrintWarningState(order, printWarningMinutes, clockNow);
    if (!warning.exceeded) return null;
    return (
      <Badge variant="outline" className="border-red-500 text-red-600 bg-red-50">
        {warning.elapsedLabel}
      </Badge>
    );
  };
  const navigate = useNavigate();
  const mounted = useRef(false);
  const [editLoading, setEditLoading] = React.useState(false);
  const [showPaymentDialog, setShowPaymentDialog] = React.useState(false);
  const [orderActionsMenuOpen, setOrderActionsMenuOpen] = React.useState(false);

  const isSecondaryMergedBill = useMemo(() => {
    if (!selectedOrder) return false;
    return orders.some((order) => order.custom_merged_pos_invoice === selectedOrder.name);
  }, [orders, selectedOrder]);

  const actions = useBillActions(selectedOrder, {
    items: selectedOrderItems,
    isSecondaryMerged: isSecondaryMergedBill,
    onPrinted: handlePrinted,
    onSplit: handleSplit,
    onMerged: handleMerged,
    onCancelled: () => {
      clearSelectedOrder();
      fetchOrders();
    },
    onReduced: () => (selectedOrder ? selectOrder(selectedOrder) : undefined),
  });

  const selectedOrderTotals = useMemo(() => {
    if (!selectedOrder) {
      return { grandTotal: 0, roundedTotal: 0 };
    }
    return getCombinedOrderTotals(selectedOrder);
  }, [selectedOrder]);

  useEffect(() => {
    setOrderActionsMenuOpen(false);
  }, [selectedOrder?.name]);

  useEffect(() => {
    if (mayBill && !statusChosen) {
      setSelectedStatus('Outstanding');
    } else {
      fetchOrders();
    }
    // Choosing a tab fetches by itself.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fetchOrders, mayBill]);

  const [riders, setRiders] = React.useState<DeliveryRider[]>([]);
  useEffect(() => {
    if (!isOutstanding) return;
    getOpenBillRiders()
      .then((list) => setRiders(list || []))
      .catch((err) => console.error('Failed to fetch riders:', err));
    // The list changes with the bills.
  }, [isOutstanding, orders]);
  const riderName = (id: string) => riders.find((r) => r.name === id)?.full_name || id;
  const showRiders = isOutstanding && (riders.length > 0 || !!riderFilter);
  // A search covers all riders on the server, so it is narrowed here.
  const visibleOrders = isOutstanding && riderFilter
    ? orders.filter((o) => o.custom_delivery_rider === riderFilter)
    : orders;

  async function openRequestedBill(order: POSInvoice) {
    if (mayBill && !isOutstanding) await setSelectedStatus('Outstanding');
    await selectOrder(orders.find((o) => o.name === order.name) ?? order);
  }

  useEffect(() => {
    if (!mounted.current) {
      mounted.current = true;
      return; // Skip the first run
    }
    fetchOrders();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [orderSearchQuery]);


  // Function to format the date and time
  const formatDateTime = (date: string, time: string) => {
    const formattedDate = new Date(date + ' ' + normalizeFrappeTime(time)).toLocaleString('en-US', {
      month: 'short',
      day: 'numeric',
      hour: 'numeric',
      minute: 'numeric',
      hour12: true
    });
    return formattedDate;
  };

  const handleOrderClick = (order: any) => {
    selectOrder(order);
  };

  // Helper function to get badge variant based on order status
  const getBadgeVariant = (status: string) => {
    switch (status) {
      case 'Draft':
      case 'Unbilled':
        return 'secondary';
      case 'Recently Paid':
      case 'Paid':
      case 'Consolidated':
        return 'default';
      case 'Return':
        return 'destructive';
      default:
        return 'default';
    }
  };

  async function handleEditOrder() {
    if (!selectedOrder) return;
    setEditLoading(true);
    try {
      const order = await fetchInvoiceByName(selectedOrder.name);
      // A table still loading must not replace the bill opened here.
      posStore.cancelTableLoad?.();
      posStore.loadSavedInvoice(order);
      // Redirect to POS page
      navigate('/register');
    } catch (err) {
      showToast.error(parseFrappeError(err, t('errors.failed_edit_order')));
    } finally {
      setEditLoading(false);
    }
  }

  function handlePrinted() {
    if (!selectedOrder) return;
    // Locally update selectedOrder.invoice_printed to 1
    const wasPrinted = Number(selectedOrder.invoice_printed) === 1;
    const printedOrder = {
      ...selectedOrder,
      invoice_printed: 1,
      custom_bill_changed_after_print: 0,
      custom_printing_time: wasPrinted
        ? selectedOrder.custom_printing_time ?? null
        : formatFrappeDatetime(new Date()),
    };
    selectOrder(printedOrder);
    if (isOutstanding) {
      fetchOrders(pagination.currentPage);
      return;
    }
    // If order was Unbilled, set to Draft and reload draft orders
    if (selectedStatus === 'Unbilled') {
      showToast.info(t('success.order_moved_to_draft'));
      setSelectedStatus('Draft');
      fetchOrders();
    }
  }

  async function handleSplit(result: SplitResult) {
    if (!selectedOrder) return;
    const childOnUnbilledTab =
      !isOutstanding &&
      !!selectedOrder.restaurant_table &&
      String(selectedOrder.invoice_printed) === '1';

    if (childOnUnbilledTab) {
      await setSelectedStatus('Unbilled');
    } else {
      await fetchOrders();
    }

    const splitGroup = await getSplitGroup(result.new_invoice).catch(() => null);
    if (splitGroup?.invoices?.length) {
      const enriched = new Map(
        splitGroup.invoices.map((inv) => [inv.name, mapSplitGroupInvoiceToPOSInvoice(inv)])
      );
      useRootStore.setState((state) => ({
        orders: state.orders.map((o) => ({ ...o, ...enriched.get(o.name) })),
      }));
    }

    const newInvoice = splitGroup?.invoices.find((inv) => inv.name === result.new_invoice);
    if (newInvoice) {
      await selectOrder(mapSplitGroupInvoiceToPOSInvoice(newInvoice));
      return;
    }

    const newOrder = useRootStore.getState().orders.find((o) => o.name === result.new_invoice);
    if (newOrder) {
      await selectOrder(newOrder);
    }
  }

  async function handleMerged() {
    if (!selectedOrder) return;
    await fetchOrders();
    const updated = useRootStore.getState().orders.find((o) => o.name === selectedOrder.name);
    if (updated) {
      await selectOrder(updated);
    }
  }

  async function openSecondaryInvoice(invoiceName: string) {
    const inList = orders.find((o) => o.name === invoiceName);
    if (inList) {
      await selectOrder(inList);
      return;
    }
    await fetchOrders();
    const refreshed = useRootStore.getState().orders.find((o) => o.name === invoiceName);
    if (refreshed) {
      await selectOrder(refreshed);
    }
  }

  async function openRelatedInvoice(sibling: SplitGroupInvoice) {
    const tab = getOrdersTabForInvoice(sibling, {
      paidLimit: posStore.posProfile?.paid_limit,
      viewAllStatus: posStore.posProfile?.view_all_status,
    });

    // Outstanding already lists every unpaid sibling.
    const stays = isOutstanding && (tab === 'Draft' || tab === 'Unbilled');
    if (!stays && tab !== selectedStatus) {
      await setSelectedStatus(tab);
    }

    const inList = useRootStore.getState().orders.find((o) => o.name === sibling.name);
    await selectOrder(inList ?? mapSplitGroupInvoiceToPOSInvoice(sibling));
  }

  const isOpenCheck = selectedOrder?.status === 'Draft' || selectedOrder?.status === 'Unbilled';

  if (error) {
    return (
      <div className="flex items-center justify-center h-screen">
        <div className="text-center">
          <p className="text-xl font-semibold text-red-600 mb-2">{t('orders.failed_to_load')}</p>
          <p className="text-gray-600">{error}</p>
        </div>
      </div>
    );
  }

  return (
    <div className="flex h-screen overflow-hidden">
      {/* Left Sidebar - Order Types */}
      <OrderStatusSidebar
        selectedStatus={selectedStatus}
        setSelectedStatus={setSelectedStatus}
        showOutstanding={mayBill}
      />

      {/* Middle Section - Order Cards */}
      <div className="flex-1 flex flex-col h-screen overflow-hidden pe-96">
        <div className="flex-1 overflow-y-auto bg-gray-50 p-4 pb-40">
          {mayBill && posStore.posProfile?.branch && (
            <BillRequestStrip
              branch={posStore.posProfile.branch}
              findBills={getOpenBillsForTable}
              onOpenBill={openRequestedBill}
            />
          )}
          {showRiders && (
            <div className="mb-4 max-w-xs">
              <Select
                className="h-11"
                aria-label={t('orders.rider_filter')}
                value={riderFilter ?? ALL_RIDERS}
                onValueChange={(value) => void setRiderFilter(value === ALL_RIDERS ? null : value)}
              >
                <SelectItem value={ALL_RIDERS}>{t('orders.all_riders')}</SelectItem>
                {riderFilter && !riders.some((r) => r.name === riderFilter) && (
                  <SelectItem value={riderFilter}>{riderFilter}</SelectItem>
                )}
                {riders.map((r) => (
                  <SelectItem key={r.name} value={r.name}>{r.full_name || r.name}</SelectItem>
                ))}
              </Select>
            </div>
          )}
          {orderLoading ? (
            <div className="flex items-center justify-center h-full">
              <Spinner  message={t('common.loading')} />
            </div>
          ) : visibleOrders.length === 0 ? (
            <div className="text-center mt-10">
              <p className="text-gray-500">{t('orders.no_orders_found')}</p>
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4 max-w-screen-xl mx-auto">
              {visibleOrders.map((order) => {
                const splitBill = isSplitBill(order);
                const mergedBill = isMergedBill(order);
                const cardTotal = mergedBill
                  ? getCombinedOrderTotals(order).roundedTotal
                  : order.rounded_total || order.grand_total;
                const tableLabel = getOrderTableLabel(order);
                const placeLabel = tableLabel
                  ? `${t('pos_ui.table')} ${tableLabel}`
                  : orderTypeLabel(order.order_type);

                return (
                <Card 
                  key={order.name} 
                  className={`p-0 bg-white hover:shadow-md transition-shadow flex flex-col overflow-hidden cursor-pointer ${
                    selectedOrder?.name === order.name ? 'ring-2 ring-blue-500 shadow-lg' : ''
                  } ${splitBill || mergedBill ? 'border-s-4 border-s-primary-500' : ''}`}
                  onClick={() => handleOrderClick(order)}
                >
                  <CardContent className="p-0 flex flex-col h-full">
                    <div className="p-3 bg-gray-50 border-b">
                    <div className="mb-1 flex items-center justify-between gap-2">
                      <h3 className="font-medium text-gray-900 text-sm truncate" title={order.name}>
                        {isOutstanding ? placeLabel : order.name}
                      </h3>
                      <div className="flex shrink-0 items-center gap-1">
                        {mergedBill && <LinkTag icon={GitMerge}>{t('bill_merge.merged_bill')}</LinkTag>}
                        {splitBill && (
                          <LinkTag icon={GitBranch}>
                            {(order.split_total ?? 0) >= 2
                              ? t('bill_split.split_indicator', {
                                  index: order.split_index ?? 0,
                                  total: order.split_total ?? 0,
                                })
                              : t('bill_split.split_bill')}
                          </LinkTag>
                        )}
                      </div>
                    </div>
                    <div className="flex items-center justify-between gap-2">
                      <div className="min-w-0">
                        <p className="text-xs text-gray-500">
                          {isOutstanding
                            ? [order.name, tableLabel && orderTypeLabel(order.order_type)]
                                .filter(Boolean).join(' • ')
                            : `${tableLabel ? `${placeLabel} • ` : ''}${orderTypeLabel(order.order_type)}`}
                        </p>
                      </div>
                      <div className="flex shrink-0 items-center gap-1">
                        {isOutstanding ? (
                          <Badge variant={printStateKey(order) === 'orders.printed' ? 'default' : 'secondary'}>
                            {t(printStateKey(order))}
                          </Badge>
                        ) : (
                          <Badge variant={getBadgeVariant(order.status)}>
                            {t(`order_status_types.${order.status.toLowerCase().replace(/ /g, '_')}`)}
                          </Badge>
                        )}
                        {renderPrintWarning(order)}
                      </div>
                    </div>
                    {mergedBill && order.custom_merged_pos_invoice && (
                      <p className="mt-2 text-xs text-primary-700">
                        {t('bill_merge.includes_bill', { invoice: order.custom_merged_pos_invoice })}
                      </p>
                    )}
                    {splitBill && order.custom_split_from && (
                      <p className="mt-2 text-xs text-primary-700">
                        {t('bill_split.split_from', { invoice: order.custom_split_from })}
                      </p>
                    )}
                    </div>

                    {/* Content section - matches MenuCard padding and structure */}
                    <div className="flex-1 p-3 flex flex-col">
                      <div className="">
                        <p className="text-sm text-gray-900">{order.customer}</p>
                      </div>

                      <div className="flex items-center gap-2 text-xs text-gray-500">
                        <Clock className="w-3.5 h-3.5" />
                        <span>{formatDateTime(order.posting_date, order.posting_time)}</span>
                        {order.age_minutes !== undefined && (
                          <span className="font-medium text-gray-700">{ageLabel(order.age_minutes)}</span>
                        )}
                      </div>
                      {isOutstanding && (order.waiter || order.custom_delivery_rider) && (
                        <p className="text-xs text-gray-500 truncate">
                          {[order.waiter, order.custom_delivery_rider && riderName(order.custom_delivery_rider)]
                            .filter(Boolean).join(' • ')}
                        </p>
                      )}
                      {!!order.items_preview?.length && (
                        <p className="mt-1 text-sm text-gray-700 line-clamp-2">
                          {order.items_preview
                            .filter((item) => item.qty > 0)
                            .map((item) => `${item.qty}× ${item.item_name}`)
                            .join(', ')}
                        </p>
                      )}

                      {/* Total - pushed to bottom like MenuCard */}
                      <div className="mt-auto pt-2">
                        <span className="text-sm font-semibold text-gray-900 tabular-nums">
                          {formatCurrency(cardTotal)}
                        </span>
                      </div>
                    </div>
                  </CardContent>
                </Card>
                );
              })}
            </div>
          )}
          {/* Pagination Controls */}
          {!orderLoading && (
            <div className="py-4">
              <div className="flex justify-center items-center gap-x-4 max-w-screen-xl mx-auto">
                <Button
                  onClick={goToPreviousPage}
                  disabled={pagination.currentPage === 1}
                  variant="outline"
                  className='w-20'
                  size="xs"
                >
                  {t('orders.pagination.previous')}
                </Button>
                <div className="flex items-center gap-2">
                  <span className="text-sm text-muted-foreground">
                    {t('orders.pagination.page', { number: pagination.currentPage.toString() })}
                  </span>
                </div>
                <Button
                  onClick={goToNextPage}
                  disabled={!pagination.hasNextPage}
                  variant="outline"
                  className='w-20'
                  size="xs"
                >
                  {t('orders.pagination.next')}
                </Button>
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Right Section - Order Details */}
      <div className="w-96 bg-white border-s border-border flex flex-col h-[calc(100vh-4rem)] fixed end-0 z-10">
        {!selectedOrder ? (
          <div className="text-center h-full flex flex-col items-center justify-center text-gray-500 p-6">
            <p className="text-lg font-medium mb-2">{t('order.select_to_view')}</p>
            <p className="text-sm">{t('orders.click_to_view')}</p>
          </div>
        ) : selectedOrderLoading ? (
          <div className="flex items-center justify-center h-full">
            <Spinner  message={t('common.loading')} />
          </div>
        ) : selectedOrderError ? (
          <div className="text-center h-full flex flex-col items-center justify-center text-red-500 p-6">
            <p className="text-lg font-medium mb-2">{t('orders.failed_to_load_details')}</p>
            <p className="text-sm">{selectedOrderError}</p>
          </div>
        ) : (
          <>
            {/* Fixed Header */}
            <div className="sticky top-0 start-0 end-0 z-20 border-b border-border bg-white px-6 py-4">
              <div className="flex items-center justify-between gap-2">
                <h2 className="min-w-0 flex-1 truncate text-xl font-semibold text-gray-900">
                  {selectedOrder.name}
                </h2>
                <div className="flex shrink-0 items-center gap-2">
                  {isOrderEditable(selectedOrder.status) && (
                    <>
                      <OrderActionsMenu
                        isOpen={orderActionsMenuOpen}
                        onOpenChange={setOrderActionsMenuOpen}
                        showMergeBill={actions.merge.allowed}
                        onMergeBill={actions.merge.run}
                        showSplitBill={actions.split.allowed}
                        onSplitBill={actions.split.run}
                        showReprintKOT={actions.reprintKot.allowed}
                        onReprintKOT={actions.reprintKot.run}
                      />
                      <button
                        type="button"
                        className="inline-flex items-center justify-center rounded-md p-2 bg-gray-100 hover:bg-gray-200 text-gray-700 focus:outline-none focus:ring-2 focus:ring-blue-500"
                        aria-label={t('orders.edit_order')}
                        onClick={handleEditOrder}
                        disabled={editLoading}
                      >
                        <Pencil className="w-4 h-4" />
                        {editLoading && <span className="ms-2 text-xs">{t('common.loading')}</span>}
                      </button>
                      {actions.cancel.allowed && (
                        <button
                          type="button"
                          className="inline-flex items-center justify-center rounded-md p-2 bg-gray-100 hover:bg-gray-200 text-red-600 focus:outline-none focus:ring-2 focus:ring-red-500"
                          aria-label={t('orders.cancel_order')}
                          onClick={actions.cancel.run}
                        >
                          <X className="w-4 h-4" />
                        </button>
                      )}
                    </>
                  )}
                  <Badge variant={getBadgeVariant(selectedOrder.status)}>
                    {t(`order_status_types.${selectedOrder.status.toLowerCase().replace(/ /g, '_')}`)}
                  </Badge>
                </div>
              </div>
              {((selectedOrder.split_total ?? 0) >= 2 ||
                isSplitBill(selectedOrder) ||
                isMergedBill(selectedOrder)) && (
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  {(selectedOrder.split_total ?? 0) >= 2 || isSplitBill(selectedOrder) ? (
                    <LinkTag icon={GitBranch}>
                      {(selectedOrder.split_total ?? 0) >= 2
                        ? t('bill_split.split_indicator', {
                            index: selectedOrder.split_index ?? 0,
                            total: selectedOrder.split_total ?? 0,
                          })
                        : t('bill_split.split_bill')}
                    </LinkTag>
                  ) : null}
                  {isMergedBill(selectedOrder) ? (
                    <LinkTag icon={GitMerge}>
                      {t('bill_merge.merged_bill')}
                    </LinkTag>
                  ) : null}
                </div>
              )}
            </div>
            {/* Scrollable Content Area */}
            <div className="flex-1 overflow-y-auto p-6 pb-40">
              <SplitGroupPanel
                invoiceName={selectedOrder.name}
                onOpenInvoice={openRelatedInvoice}
              />

              <MergedBillPanel
                order={selectedOrder}
                onOpenSecondary={openSecondaryInvoice}
              />

              <div className="mb-6">
                <div className="grid grid-cols-2 gap-4">
                  {/* First column: customer and time */}
                  <div className="space-y-3">
                    <div className="flex items-center gap-3 text-sm">
                      <User className="w-4 h-4 text-gray-500" />
                      <span className="text-gray-900 font-medium">{selectedOrder.customer}</span>
                    </div>
                    <div className="flex items-center gap-3 text-sm">
                      <Clock className="w-4 h-4 text-gray-500" />
                      <span className="text-gray-600">{formatDateTime(selectedOrder.posting_date, selectedOrder.posting_time)}</span>
                    </div>
                  </div>
                  {/* Second column: waiter and table */}
                  <div className="space-y-3">
                    <div className="flex items-center gap-3 text-sm">
                      <UserCheck className="w-4 h-4 text-gray-500" />
                      <span className="text-gray-600">{selectedOrder.waiter}</span>
                    </div>
                    {selectedOrder.restaurant_table && (
                      <div className="flex items-center gap-3 text-sm">
                        <Receipt className="w-4 h-4 text-gray-500" />
                        <span className="text-gray-600">{getOrderTableLabel(selectedOrder)}</span>
                      </div>
                    )}
                  </div>
                </div>
              </div>

              {/* Order Items */}
              <div className="mb-6">
                <h3 className="text-lg font-semibold text-gray-900 mb-4">{t('order.items_title')}</h3>
                <div className="space-y-3">
                  {/* qty === 0 rows are a fully-reduced item kept server-side
                      (zeroed, not deleted -- see ury_pos_invoice_qty_reduction's
                      full-removal note) and must stay hidden here. */}
                  {selectedOrderItems.filter((item) => !item.is_disposable && item.qty > 0).map((item, index) => {
                    const discountPercentage = item.rate < item.price_list_rate
                      ? Math.round(((item.price_list_rate - item.rate) / item.price_list_rate) * 100)
                      : null;
                    const canReduceQty = actions.reduceQty.allowed && item.qty > 0;
                    const isReducingThisItem = actions.reducingItemKey === item.name;

                    return (
                      <div key={index} className="flex justify-between items-start py-2 border-b border-gray-100">
                        <div className="flex-1">
                          <div className="flex items-center gap-2">
                            <p className="text-sm font-medium text-gray-900">{item.item_name}</p>
                            {discountPercentage !== null && (
                              <Badge className="shrink-0 bg-red-50 text-red-700 border-red-200 hover:bg-red-50 text-xs">
                                -{discountPercentage}%
                              </Badge>
                            )}
                          </div>
                          <div className="flex items-center gap-2 mt-0.5">
                            {canReduceQty && (
                              <button
                                type="button"
                                onClick={() => actions.reduceQty.run(item)}
                                disabled={isReducingThisItem}
                                aria-label={`Reduce quantity of ${item.item_name}`}
                                className="flex items-center justify-center w-5 h-5 rounded-full border border-gray-300 text-gray-600 hover:bg-gray-100 disabled:opacity-50 disabled:cursor-not-allowed"
                              >
                                {isReducingThisItem ? (
                                  <Spinner className="w-3 h-3" hideMessage message="" />
                                ) : (
                                  <Minus className="w-3 h-3" />
                                )}
                              </button>
                            )}
                            <p className="text-xs text-gray-500">{t('orders.qty_label', { qty: item.qty })}</p>
                          </div>
                        </div>
                        <div className="text-end">
                          <p className="text-sm font-semibold text-gray-900">
                            {formatCurrency(item.amount)}
                          </p>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>

              {/* Taxes */}
              {selectedOrderTaxes.length > 0 && (
                <div className="mb-6">
                  <h3 className="text-lg font-semibold text-gray-900 mb-4">{t('order.taxes_charges')}</h3>
                  <div className="space-y-2">
                    {selectedOrderTaxes.map((tax, index) => (
                      <div key={index} className="flex justify-between items-center py-1">
                        <span className="text-sm text-gray-600">{tax.description}</span>
                        <span className="text-sm font-medium text-gray-900">
                          {formatCurrency(tax.rate)}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>

            {/* Sticky Bottom Section: Total, then Print | Split | Settle */}
            <div className="border-t border-border p-4 bg-gray-50 sticky bottom-0 start-0 end-0 z-10">
              <div className="mb-3 flex items-end justify-end text-xl font-bold text-gray-900 whitespace-nowrap">
                {isMergedBill(selectedOrder) ? (
                  <span className="flex flex-col items-end leading-tight">
                    <span className="text-xs font-medium text-gray-500">{t('bill_merge.combined_total')}</span>
                    <span>{formatCurrency(selectedOrderTotals.roundedTotal)}</span>
                  </span>
                ) : (
                  formatCurrency(selectedOrder.rounded_total || selectedOrder.grand_total)
                )}
              </div>
              <div className="flex flex-wrap items-center gap-2 w-full">
                <Button
                  variant="outline"
                  className="min-h-11 flex-1 gap-2"
                  onClick={actions.print.run}
                  disabled={actions.isPrinting}
                >
                  {actions.isPrinting ? <Spinner className="w-5 h-5" hideMessage  message={t('common.loading')} /> : <Printer className="w-4 h-4" />}
                  {t(isOpenCheck ? 'orders.print_bill' : 'orders.print_receipt')}
                </Button>
                {isOpenCheck && actions.split.allowed && (
                  <Button variant="outline" className="min-h-11 flex-1" onClick={actions.split.run}>
                    {t('bill_split.split_bill')}
                  </Button>
                )}
                {/* Recently Paid stays editable, under its old label. */}
                {isOrderEditable(selectedOrder.status) && (
                  <Button
                    className="min-h-11 basis-full"
                    onClick={() => setShowPaymentDialog(true)}
                  >
                    {t(isOpenCheck ? 'orders.settle_bill' : 'order.payment')}
                  </Button>
                )}
              </div>
            </div>
          </>
        )}
      </div>
      {showPaymentDialog && selectedOrder && (
        <PaymentDialog
          order={selectedOrder}
          onClose={() => setShowPaymentDialog(false)}
          grandTotal={selectedOrderTotals.grandTotal}
          roundedTotal={selectedOrderTotals.roundedTotal}
          invoice={selectedOrder.name}
          customer={selectedOrder.customer}
          posProfile={posStore.posProfile?.name || ''}
          table={selectedOrder.restaurant_table || null}
          tableLabel={getOrderTableLabel(selectedOrder)}
          cashier={posStore.posProfile?.cashier || ''}
          owner={posStore.posProfile?.cashier || ''}
          fetchOrders={fetchOrders}
          clearSelectedOrder={clearSelectedOrder}
          discountPercentage={selectedOrder.additional_discount_percentage}
          discountAmount={selectedOrder.discount_amount}
        />
      )}
      <BillActionDialogs actions={actions} />
    </div>
  );
};
