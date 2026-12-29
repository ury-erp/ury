import { useCallback, useEffect, useRef, useState } from 'react';
import {
  getCombinedOrderTotals,
  getOpenBillsForTable,
  getPOSInvoices,
  isMergedBill,
  searchPosInvoice,
} from '../../lib/invoice-api';
import type { POSInvoice } from '../../store/slices/orders-slice';

const SEARCH_DELAY_MS = 300;

/** Open bills of a table, printed ones included. */
export const openTableBills = (table: string) => getOpenBillsForTable(table);

/** What a bill list shows: a merged bill carries the combined total of both. */
export function billTotal(
  bill: {
    grand_total?: number;
    rounded_total?: number;
    custom_merged_pos_invoice?: string | null;
    custom_merged_total?: number | null;
  },
  noRounding = false,
): number {
  const rounded = noRounding ? 0 : bill.rounded_total || 0;
  if (!isMergedBill(bill)) return rounded || bill.grand_total || 0;
  return getCombinedOrderTotals({
    rounded_total: rounded,
    grand_total: bill.grand_total,
    custom_merged_total: bill.custom_merged_total ?? undefined,
  }).roundedTotal;
}

export interface OpenBillsOptions {
  pageSize?: number;
  /** No fetching while true (an order is being sent); reloads when it clears. */
  paused?: boolean;
  /** Newest bill first instead of oldest first. Paging is ordered by the server; search results are not. */
  newestFirst?: boolean;
}

/** Outstanding bills, oldest first unless asked otherwise, apart from the Orders screen's own list and filters. */
export function useOpenBills({ pageSize = 10, paused = false, newestFirst = false }: OpenBillsOptions = {}) {
  const [list, setList] = useState<{ bills: POSInvoice[]; hasMore: boolean }>({ bills: [], hasMore: false });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);
  const [search, setSearchText] = useState('');
  const [tick, setTick] = useState(0);
  // A slow answer must not replace a newer one.
  const request = useRef(0);
  const loaded = useRef(0);

  const load = useCallback(async (start: number, limit: number, query: string) => {
    const id = ++request.current;
    setLoading(true);
    setError(false);
    try {
      let rows: POSInvoice[];
      let hasMore = false;
      if (query) {
        // The search has no paging.
        rows = (await searchPosInvoice(query, 'Outstanding'))?.data ?? [];
      } else {
        const page = await getPOSInvoices({
          status: 'Outstanding',
          limit,
          limit_start: start,
          ...(newestFirst ? { newest_first: 1 as const } : {}),
        });
        rows = page.invoices as unknown as POSInvoice[];
        hasMore = page.hasMore;
      }
      if (id !== request.current) return;
      setList(previous => {
        // A bill paid meanwhile shifts the pages, so a row can come twice.
        const bills = start
          ? [...previous.bills, ...rows.filter(row => !previous.bills.some(b => b.name === row.name))]
          : rows;
        loaded.current = start + rows.length;
        return { bills, hasMore };
      });
    } catch (failure) {
      if (id !== request.current) return;
      console.error('Failed to fetch open bills:', failure);
      setError(true);
    }
    setLoading(false);
  }, [newestFirst]);

  useEffect(() => {
    if (paused) return;
    const query = search.trim();
    const run = () => void load(0, Math.max(pageSize, loaded.current), query);
    if (!query) {
      run();
      return;
    }
    const timer = setTimeout(run, SEARCH_DELAY_MS);
    return () => clearTimeout(timer);
  }, [load, pageSize, paused, search, tick]);

  return {
    bills: list.bills,
    hasMore: list.hasMore,
    loading,
    error,
    search,
    setSearch: (value: string) => {
      loaded.current = 0;
      setSearchText(value);
    },
    loadMore: () => {
      if (!loading && list.hasMore) void load(loaded.current, pageSize, '');
    },
    refresh: useCallback(() => setTick(n => n + 1), []),
  };
}
