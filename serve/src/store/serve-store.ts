import { create } from 'zustand'
import { storage, siteCurrencyCode } from '@ury/core'
// Subpath import: keeps this pure helper independent of tests that mock the '@ury/core' barrel.
import { resolveDefaultCustomer } from '@ury/core/default-customer'
import { getRestaurantMenu, type MenuItem as APIMenuItem } from '../lib/menu-api'
import { getCurrencyInfo, getCombinedPosProfile, type PosProfileCombined } from '../lib/pos-profile-api'
import { getTableOrder, type TableOrder } from '../lib/order-api'
import { getCustomerGroups, getCustomerTerritories } from '../lib/customer-api'
import { lastCounter } from '../lib/last-counter'
import { DEFAULT_ORDER_TYPE, DELIVERY, DINE_IN, TAKEAWAY, type OrderType } from '../data/order-types'

const MIN_QUANTITY = 0.001
const MAX_QUANTITY = 999
const MIN_PAX = 1
const MAX_PAX = 50

/** draftTable sentinel for takeaway carts (no restaurant table). */
export const TAKEAWAY_DRAFT_KEY = 'takeaway'
/** draftTable sentinel for delivery carts (no restaurant table). */
export const DELIVERY_DRAFT_KEY = 'delivery'

/**
 * Delivery gets only its own per-order-type default customer; unlike other types it
 * never falls back to the profile-level default, so the customer stays empty.
 */
function resolveCustomerFor(type: OrderType, posProfile: Parameters<typeof resolveDefaultCustomer>[1]) {
  if (type === DELIVERY) {
    return resolveDefaultCustomer(type, posProfile ? { order_type_customer_map: posProfile.order_type_customer_map } : posProfile)
  }
  return resolveDefaultCustomer(type, posProfile)
}

/**
 * Coerce pax from API/UI input to a positive integer.
 * Frappe often returns `no_of_pax` as a string; `"1" + 1` becomes `"11"`.
 */
export function normalizePax(value: unknown): number {
  const n = Math.trunc(Number(value))
  if (!Number.isFinite(n) || n < MIN_PAX) return MIN_PAX
  return Math.min(MAX_PAX, n)
}

function draftKeyForCart(state: { selectedTable: string | null; selectedOrderType: OrderType }): string | null {
  if (state.selectedTable) return state.selectedTable
  if (state.selectedOrderType === TAKEAWAY) return TAKEAWAY_DRAFT_KEY
  if (state.selectedOrderType === DELIVERY) return DELIVERY_DRAFT_KEY
  return null
}

export interface MenuItem extends Omit<APIMenuItem, 'rate' | 'item_image' | 'disabled'> {
  id: string
  name: string
  image: string | null
  price: number
  quantity?: number
  description?: string
  special_dish?: 1 | 0
  category?: string
  disabled?: 0 | 1 | boolean
  variants?: Array<{ id: string; name: string; price: number }>
  addons?: Array<{ id: string; name: string; price: number }>
  selectedVariant?: { id: string; name: string; price: number }
  selectedAddons?: Array<{ id: string; name: string; price: number }>
  uniqueId?: string
  tax_rate?: number
  course_label?: string
  /**
   * Stable server-side line identity for this cart line.
   *
   * Loaded lines use `POS Invoice Item-reservation_line_key` when present;
   * new lines use the locally generated `uniqueId`. The same string is
   * echoed on every `sync_order` so the backend diffs by identity (B02b).
   * Never derive this from the invoice child row's `name`.
   */
  reservationLineKey?: string
  /** POS Invoice Item row `name` from a fresh load — not a stable sync identity. */
  invoiceItemName?: string
}

export interface Customer {
  id: string
  name: string
  phone: string
}

/**
 * Where the current customer came from:
 *  - 'auto'   preselected from the POS Profile default for the order type; follows order-type changes
 *  - 'manual' picked or cleared by the user; never overwritten by order-type changes
 *  - 'order'  loaded from an existing order; never overwritten
 */
export type CustomerSource = 'auto' | 'manual' | 'order'

export interface OrderItem extends MenuItem {
  quantity: number
  comment?: string
}

export interface Category {
  name: string
  label: string
}

/** Snapshot of last server-loaded order used by hasUnsentDraft. */
export interface DraftBaseline {
  lines: Array<{ uniqueId: string; quantity: number; comment: string }>
  customerId: string | null
  noOfPax: number
  orderComment: string
}


function generateUniqueId(item: OrderItem, indexHint = 0): string {
  // Never seed identity from the invoice child-row `name` (autoname regenerates
  // on every sync_order save). Content + indexHint keeps same-item lines distinct.
  const variant = item.selectedVariant?.id || ''
  const addons = (item.selectedAddons || []).map((a) => a.id).sort().join(',')
  const rate = Number(item.price) || 0
  return `${item.id}|${variant}|${addons}|${rate}|${item.comment || ''}|${indexHint}`
}

function normalizeDisabled(value: unknown): 0 | 1 | boolean | undefined {
  if (value === undefined || value === null) return undefined
  if (typeof value === 'boolean') return value
  if (value === 1 || value === '1' || value === true) return 1
  if (value === 0 || value === '0' || value === false) return 0
  return Boolean(value)
}

function mapMenuItems(items: APIMenuItem[]): MenuItem[] {
  return items.map((item) => ({
    ...item,
    id: item.item,
    name: item.item_name,
    image: item.item_image || null,
    price: Number(item.rate) || 0,
    disabled: normalizeDisabled((item as { disabled?: unknown }).disabled),
  }))
}

interface ServeState {
  menuItems: MenuItem[]
  categories: Category[]
  activeOrders: OrderItem[]
  selectedCategory: string
  selectedTable: string | null
  selectedRoom: string | null
  /** Room tab last chosen on the Tables page; survives Tables remounts. */
  lastBrowsedRoom: string | null
  draftTable: string | null
  searchQuery: string
  selectedCustomer: Customer | null
  customerSource: CustomerSource
  selectedOrderType: OrderType
  quickFilter: 'all' | 'special'
  selectedItem: MenuItem | null
  menuLoading: boolean
  orderLoading: boolean
  profileLoading: boolean
  error: string | null
  currency: string
  currencySymbol: string | null
  isUpdatingOrder: boolean
  orderId: string | null
  posProfile: PosProfileCombined | null
  customerGroups: string[]
  territories: string[]
  tableOrder: TableOrder | null
  isInitializing: boolean
  orderComment: string
  noOfPax: number
  lastModifiedTime: string | null
  submitting: boolean
  needsReconcile: boolean
  setNeedsReconcile: (value: boolean) => void
  loadGeneration: number
  draftBaseline: DraftBaseline | null

  initializeApp: () => Promise<void>
  fetchPosProfile: (counter?: string) => Promise<void>
  /** Switch to another counter's POS Profile; no-op when it is already loaded. */
  selectCounter: (counter: string) => Promise<void>
  fetchMenuItems: () => Promise<void>
  addToOrder: (item: OrderItem) => Promise<void>
  removeFromOrder: (uniqueId: string) => Promise<void>
  updateQuantity: (uniqueId: string, quantity: number) => Promise<void>
  updateItemComment: (uniqueId: string, comment: string) => void
  clearOrder: () => Promise<void>
  setSelectedCategory: (category: string) => void
  setSearchQuery: (query: string) => void
  setSelectedCustomer: (customer: Customer | null) => void
  setSelectedTable: (table: string | null, room: string | null, doNotLoadOrder?: boolean) => void
  setLastBrowsedRoom: (room: string | null) => void
  setSelectedOrderType: (type: OrderType) => void
  /** Preselect the profile's default customer for the current order type (new, non-manual orders only). */
  applyAutoCustomer: () => void
  /** Enter takeaway mode: TAKEAWAY type, clear stale table/room; keep takeaway draft if present. */
  startTakeaway: () => void
  /** Enter delivery mode: same as takeaway but with the Delivery type and its own draft key. */
  startDelivery: () => void
  startTableless: (type: typeof TAKEAWAY | typeof DELIVERY) => void
  setQuickFilter: (filter: 'all' | 'special') => void
  setSelectedItem: (item: MenuItem | null) => void
  setOrderComment: (comment: string) => void
  setNoOfPax: (pax: number) => void
  setSubmitting: (value: boolean) => void
  fetchCustomerGroups: () => Promise<void>
  fetchTerritories: () => Promise<void>
  loadTableOrder: (table: string, opts?: { force?: boolean }) => Promise<void>
  clearTableOrder: (opts?: { preserveDraft?: boolean }) => void
  discardDraft: () => void
  hasUnsentDraft: () => boolean
  /** Current draft destination: table name, `takeaway`, or null. */
  getDraftDestination: () => string | null
  resetOrderState: () => void
  isOrderInteractionDisabled: () => boolean
  validateQuantity: (quantity: number) => boolean
}


function snapshotBaseline(
  orders: OrderItem[],
  customer: Customer | null,
  noOfPax: number,
  orderComment: string
): DraftBaseline {
  return {
    lines: orders.map((item) => ({
      uniqueId: item.uniqueId || generateUniqueId(item),
      quantity: item.quantity,
      comment: item.comment || '',
    })),
    customerId: customer?.id ?? null,
    noOfPax,
    orderComment: orderComment || '',
  }
}

function baselinesDiffer(baseline: DraftBaseline, state: {
  activeOrders: OrderItem[]
  selectedCustomer: Customer | null
  noOfPax: number
  orderComment: string
}): boolean {
  if ((state.selectedCustomer?.id ?? null) !== baseline.customerId) return true
  if (state.noOfPax !== baseline.noOfPax) return true
  if ((state.orderComment || '') !== baseline.orderComment) return true
  if (state.activeOrders.length !== baseline.lines.length) return true
  const baseMap = new Map(baseline.lines.map((l) => [l.uniqueId, l]))
  for (const item of state.activeOrders) {
    const uid = item.uniqueId || ''
    const base = baseMap.get(uid)
    if (!base) return true
    if (base.quantity !== item.quantity) return true
    if ((base.comment || '') !== (item.comment || '')) return true
  }
  return false
}

// Only the newest profile request may set the counter.
let profileRequest = 0

export const useServeStore = create<ServeState>((set, get) => ({
  menuItems: [],
  categories: [],
  activeOrders: [],
  selectedCategory: '',
  selectedTable: null,
  selectedRoom: null,
  lastBrowsedRoom: null,
  draftTable: null,
  searchQuery: '',
  selectedCustomer: null,
  customerSource: 'auto' as CustomerSource,
  selectedOrderType: DEFAULT_ORDER_TYPE,
  quickFilter: 'all',
  selectedItem: null,
  menuLoading: false,
  orderLoading: false,
  profileLoading: false,
  error: null,
  currency: siteCurrencyCode() || 'INR',
  currencySymbol: null,
  isUpdatingOrder: false,
  orderId: null,
  posProfile: null,
  customerGroups: [],
  territories: [],
  tableOrder: null,
  isInitializing: false,
  orderComment: '',
  noOfPax: 1,
  lastModifiedTime: null,
  submitting: false,
  needsReconcile: false,
  setNeedsReconcile: (value) => set({ needsReconcile: value }),
  loadGeneration: 0,
  draftBaseline: null,

  initializeApp: async () => {
    set({ isInitializing: true, error: null })
    try {
      const counter = lastCounter() ?? undefined
      await get()
        .fetchPosProfile(counter)
        .catch((error) => {
          if (!counter) throw error
          return get().fetchPosProfile()
        })
      if (get().posProfile?.name) {
        await get().fetchMenuItems()
      }
    } catch (error) {
      set({ error: (error as Error).message })
    } finally {
      set({ isInitializing: false })
    }
  },

  selectCounter: async (counter) => {
    // Counted even when nothing changes, so a slower earlier read cannot undo this choice.
    profileRequest++
    if (counter !== get().posProfile?.name) await get().fetchPosProfile(counter)
  },

  fetchPosProfile: async (counter) => {
    const request = ++profileRequest
    set({ profileLoading: true })
    try {
      const profile = await getCombinedPosProfile(counter)
      if (request !== profileRequest) return
      set({ posProfile: profile })
      get().applyAutoCustomer()
      if (profile.currency) {
        const info = await getCurrencyInfo(profile.currency)
        storage.setItem('currencySymbol', info.symbol || profile.currency)
        set({ currency: profile.currency, currencySymbol: info.symbol })
      }
    } catch (error) {
      set({ error: (error as Error).message })
      throw error
    } finally {
      set({ profileLoading: false })
    }
  },

  fetchMenuItems: async () => {
    const { posProfile, selectedRoom, selectedOrderType } = get()
    if (!posProfile?.name) return
    set({ menuLoading: true })
    try {
      const items = await getRestaurantMenu(posProfile.name, selectedRoom, selectedOrderType)
      const mapped = mapMenuItems(items)
      const courses = Array.from(new Set(mapped.map((i) => i.course).filter(Boolean)))
      set({
        menuItems: mapped,
        categories: courses.map((name) => ({ name: name as string, label: name as string })),
        menuLoading: false,
      })
    } catch (error) {
      set({ error: (error as Error).message, menuLoading: false })
      throw error
    }
  },

  addToOrder: async (item) => {
    if (!get().validateQuantity(item.quantity)) return
    const uniqueId = item.uniqueId || generateUniqueId(item)
    const reservationLineKey = item.reservationLineKey || uniqueId
    const existingIndex = get().activeOrders.findIndex((row) => row.uniqueId === uniqueId)
    const draftTable = draftKeyForCart(get())
    if (existingIndex >= 0 && !item.invoiceItemName) {
      const existing = get().activeOrders[existingIndex]
      const next = [...get().activeOrders]
      next[existingIndex] = {
        ...existing,
        quantity: existing.quantity + item.quantity,
        comment: item.comment !== undefined ? item.comment : existing.comment,
      }
      set({ activeOrders: next, draftTable })
      return
    }
    set({
      activeOrders: [...get().activeOrders, { ...item, uniqueId, reservationLineKey }],
      draftTable,
    })
  },

  removeFromOrder: async (uniqueId) => {
    set({ activeOrders: get().activeOrders.filter((item) => item.uniqueId !== uniqueId) })
  },

  updateQuantity: async (uniqueId, quantity) => {
    if (!Number.isFinite(quantity) || quantity < 0) return
    if (quantity === 0) {
      await get().removeFromOrder(uniqueId)
      return
    }
    if (!get().validateQuantity(quantity)) return
    set({
      activeOrders: get().activeOrders.map((item) =>
        item.uniqueId === uniqueId ? { ...item, quantity } : item
      ),
    })
  },

  updateItemComment: (uniqueId, comment) => {
    set({
      activeOrders: get().activeOrders.map((item) =>
        item.uniqueId === uniqueId ? { ...item, comment } : item
      ),
    })
  },

  clearOrder: async () => set({ activeOrders: [] }),
  setSelectedCategory: (category) => set({ selectedCategory: category }),
  setSearchQuery: (query) => set({ searchQuery: query }),
  setSelectedCustomer: (customer) => set({ selectedCustomer: customer, customerSource: 'manual' }),
  applyAutoCustomer: () => {
    const { isUpdatingOrder, customerSource, selectedOrderType, posProfile } = get()
    if (isUpdatingOrder || customerSource !== 'auto') return
    set({ selectedCustomer: resolveCustomerFor(selectedOrderType, posProfile) })
  },
  setSelectedOrderType: (type) => {
    const { isUpdatingOrder, customerSource, posProfile } = get()
    // Re-resolve only while the customer is auto-set on a new order; a manual pick,
    // a customer loaded from an order and any order being updated are never touched.
    const followDefault = !isUpdatingOrder && customerSource === 'auto'
    set({
      selectedOrderType: type,
      // A new order of another type starts a fresh menu; an invoice being edited keeps its search.
      ...(isUpdatingOrder ? {} : { searchQuery: '' }),
      ...(followDefault ? { selectedCustomer: resolveCustomerFor(type, posProfile) } : {}),
    })
    void get().fetchMenuItems()
  },
  setQuickFilter: (filter) => set({ quickFilter: filter }),
  setSelectedItem: (item) => set({ selectedItem: item }),
  setOrderComment: (comment) => set({ orderComment: comment }),
  setNoOfPax: (pax) => set({ noOfPax: normalizePax(pax) }),
  setSubmitting: (value) => set({ submitting: value }),

  setSelectedTable: (table, room, doNotLoadOrder = false) => {
    const { isUpdatingOrder, customerSource, posProfile } = get()
    const followDefault = !!table && !isUpdatingOrder && customerSource === 'auto'
    const tableChanged = table !== get().selectedTable
    set({
      selectedTable: table,
      selectedRoom: room,
      // A different table is a new order context: drop the previous menu search.
      ...(tableChanged ? { searchQuery: '' } : {}),
      ...(table ? { selectedOrderType: DINE_IN } : {}),
      ...(followDefault ? { selectedCustomer: resolveDefaultCustomer(DINE_IN, posProfile) } : {}),
    })
    if (table) {
      if (!doNotLoadOrder) void get().loadTableOrder(table)
    }
    if (room) void get().fetchMenuItems()
  },

  setLastBrowsedRoom: (room) => set({ lastBrowsedRoom: room }),

  startTakeaway: () => get().startTableless(TAKEAWAY),
  startDelivery: () => get().startTableless(DELIVERY),

  startTableless: (type) => {
    const state = get()
    const draftKey = type === DELIVERY ? DELIVERY_DRAFT_KEY : TAKEAWAY_DRAFT_KEY
    const preserveDraft =
      state.hasUnsentDraft() &&
      (state.draftTable === draftKey || (!state.draftTable && !state.selectedTable))

    // A fresh entry gets the order type's default customer; an existing unsent
    // draft keeps whatever customer it already has.
    const freshEntry = !state.hasUnsentDraft()

    set({
      selectedOrderType: type,
      selectedTable: null,
      selectedRoom: null,
      ...(freshEntry
        ? {
            searchQuery: '',
            selectedCustomer: resolveCustomerFor(type, state.posProfile),
            customerSource: 'auto' as CustomerSource,
          }
        : {}),
      draftTable: preserveDraft ? draftKey : state.hasUnsentDraft() ? state.draftTable : null,
    })
    void get().fetchMenuItems()
  },

  fetchCustomerGroups: async () => {
    const groups = await getCustomerGroups()
    set({ customerGroups: groups.map((g: { name: string }) => g.name) })
  },

  fetchTerritories: async () => {
    const terrs = await getCustomerTerritories()
    set({ territories: terrs.map((row: { name: string }) => row.name) })
  },

  loadTableOrder: async (table, opts) => {
    const generation = get().loadGeneration + 1
    set({ orderLoading: true, error: null, loadGeneration: generation })
    try {
      const response = await getTableOrder(table)
      if (get().loadGeneration !== generation) {
        if (opts?.force) throw new Error('Order changed while reloading. Try again.')
        return
      }
      const order = response.message
      if (order?.name && order.items?.length) {
        const orderItems: OrderItem[] = order.items.map((item, index) => {
          const mapped: OrderItem = {
            id: item.item_code,
            name: item.item_name,
            price: item.rate,
            quantity: item.qty,
            image: item.image || null,
            item: item.item_code,
            item_name: item.item_name,
            course: '',
            description: item.description || '',
            special_dish: 0,
            tax_rate: 0,
            comment: item.comment || '',
            invoiceItemName: item.name,
          }
          // Prefer the persisted server key so identity survives round-trips.
          // Legacy unkeyed rows fall back to a local uniqueId (server adopts it).
          const uniqueId = item.reservation_line_key || generateUniqueId(mapped, index)
          return {
            ...mapped,
            uniqueId,
            reservationLineKey: item.reservation_line_key || uniqueId,
          }
        })
        const selectedCustomer = order.customer
          ? { id: order.customer, name: order.customer_name, phone: order.mobile_number }
          : null
        const noOfPax = normalizePax(order.no_of_pax)
        const orderComment = order.custom_comments || ''
        set({
          tableOrder: response,
          activeOrders: orderItems,
          selectedCustomer,
          customerSource: 'order',
          isUpdatingOrder: true,
          orderId: order.name,
          noOfPax,
          lastModifiedTime: order.modified || null,
          orderComment,
          draftTable: table,
          draftBaseline: snapshotBaseline(orderItems, selectedCustomer, noOfPax, orderComment),
          error: null,
        })
      } else {
        // Explicit reconcile must apply server empty state; otherwise preserve local draft.
        const keepDraft =
          !opts?.force &&
          get().draftTable === table &&
          (get().hasUnsentDraft() || get().activeOrders.some((i) => !i.invoiceItemName))
        if (!keepDraft) {
          const state = get()
          set({
            tableOrder: null,
            activeOrders: [],
            selectedCustomer: resolveDefaultCustomer(state.selectedOrderType, state.posProfile),
            customerSource: 'auto',
            isUpdatingOrder: false,
            orderId: null,
            noOfPax: 1,
            lastModifiedTime: null,
            orderComment: '',
            draftTable: table,
            draftBaseline: null,
            error: null,
          })
        } else {
          set({ tableOrder: null, isUpdatingOrder: false, orderId: null, error: null })
        }
      }
    } catch (error) {
      if (get().loadGeneration !== generation) {
        if (opts?.force) throw new Error('Order changed while reloading. Try again.')
        return
      }
      // Keep the in-progress draft — never clear cart on fetch failure.
      set({
        error: error instanceof Error ? error.message : 'Failed to load table order',
      })
      throw error instanceof Error ? error : new Error('Failed to load table order')
    } finally {
      if (get().loadGeneration === generation) set({ orderLoading: false })
    }
  },

  clearTableOrder: (opts) => {
    if (opts?.preserveDraft && get().hasUnsentDraft()) return
    set({
      needsReconcile: false,
      tableOrder: null,
      activeOrders: [],
      selectedCustomer: resolveDefaultCustomer(get().selectedOrderType, get().posProfile),
      customerSource: 'auto',
      isUpdatingOrder: false,
      orderId: null,
      noOfPax: 1,
      lastModifiedTime: null,
      orderComment: '',
      searchQuery: '',
      draftTable: null,
      draftBaseline: null,
    })
  },

  discardDraft: () => {
    set({
      needsReconcile: false,
      activeOrders: [],
      selectedCustomer: resolveDefaultCustomer(get().selectedOrderType, get().posProfile),
      customerSource: 'auto',
      isUpdatingOrder: false,
      orderId: null,
      noOfPax: 1,
      lastModifiedTime: null,
      orderComment: '',
      searchQuery: '',
      draftTable: null,
      tableOrder: null,
      draftBaseline: null,
    })
  },

  hasUnsentDraft: () => {
    const state = get()
    const { activeOrders, isUpdatingOrder, draftTable, draftBaseline } = state
    if (state.needsReconcile) return true
    if (!draftTable && activeOrders.length === 0) return false
    if (!isUpdatingOrder) return activeOrders.length > 0
    if (activeOrders.some((item) => !item.invoiceItemName)) return true
    if (!draftBaseline) return activeOrders.length > 0
    return baselinesDiffer(draftBaseline, state)
  },

  getDraftDestination: () => {
    const state = get()
    if (!state.hasUnsentDraft()) return null
    if (state.draftTable) return state.draftTable
    if (!state.selectedTable && state.activeOrders.length > 0) return TAKEAWAY_DRAFT_KEY
    return state.selectedTable
  },

  resetOrderState: () => {
    set({
      needsReconcile: false,
      selectedCustomer: resolveDefaultCustomer(DEFAULT_ORDER_TYPE, get().posProfile),
      customerSource: 'auto',
      selectedTable: null,
      selectedRoom: null,
      isUpdatingOrder: false,
      orderId: null,
      activeOrders: [],
      selectedItem: null,
      orderComment: '',
      noOfPax: 1,
      lastModifiedTime: null,
      selectedOrderType: DEFAULT_ORDER_TYPE,
      searchQuery: '',
      draftTable: null,
      draftBaseline: null,
    })
    void get().fetchMenuItems()
  },

  isOrderInteractionDisabled: () => get().orderLoading || get().submitting || get().needsReconcile,
  validateQuantity: (quantity) =>
    Number.isFinite(quantity) && quantity >= MIN_QUANTITY && quantity <= MAX_QUANTITY,
}))
