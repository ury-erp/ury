import { create } from 'zustand';
import { v4 as uuidv4 } from 'uuid';
import { storage, siteCurrencyCode, currencyDisplaySymbol } from '@ury/core';
// Subpath import: keeps this pure helper independent of tests that mock the '@ury/core' barrel.
import { resolveDefaultCustomer, profileLacksDefaultCustomerConfig } from '@ury/core/default-customer';
import { getRestaurantMenu, getAggregatorMenu, MenuItem as APIMenuItem } from '../lib/menu-api';
import { getCurrencyInfo, PosProfileCombined, getCombinedPosProfile } from '../lib/pos-profile-api';
import { getMenuCourses } from '../lib/menu-course-api';
import { getCustomerGroups, getCustomerTerritories } from '../lib/customer-api';
import { DEFAULT_ORDER_TYPE, OrderType } from '../data/order-types';
import { getTableOrder, POSInvoice, POSInvoiceItem, TableOrder } from '../lib/order-api';
import type { CartSnapshot, OrderTypeSwitch, SavedInvoice } from '../register/engine/types';
import { getPaymentModes } from '../lib/payment-api';
import { linesToSend, saveLater, withLater } from '../register/engine/gaps/fire-later';
import { showToast } from '@ury/ui';
import { t } from '../i18n';

// Constants
const MAX_QUANTITY = 99;
const MIN_QUANTITY = 0;

// Custom error class for cart operations
class CartError extends Error {
  constructor(message: string) {
    super(message);
    this.name = 'CartError';
  }
}

// Extend the API MenuItem to include UI-specific properties
export interface MenuItem extends Omit<APIMenuItem, 'rate' | 'item_image'> {
  id: string;
  name: string;
  image: string | null;
  price: number;
  quantity?: number;
  description?: string;
  special_dish?: 1 | 0;
  category?: string;
  variants?: Array<{ id: string; name: string; price: number }>;
  addons?: Array<{ id: string; name: string; price: number; category: 'sides' | 'drinks' | 'desserts' }>;
  selectedVariant?: { id: string; name: string; price: number };
  selectedAddons?: Array<{ id: string; name: string; price: number }>;
  uniqueId?: string;
  tax_rate?: number;
  /** Till-only: held back from sends until fired. */
  fireLater?: boolean;
}

export interface Customer {
  id: string;
  name: string;
  phone: string;
}

/**
 * Where the current customer came from:
 *  - 'auto'   preselected from the POS Profile default for the order type; follows order-type changes
 *  - 'manual' picked or cleared by the user; never overwritten by order-type changes
 *  - 'order'  loaded from an existing order; never overwritten
 */
export type CustomerSource = 'auto' | 'manual' | 'order';

export interface OrderItem extends MenuItem {
  quantity: number;
  selectedVariant?: { id: string; name: string; price: number };
  selectedAddons?: { id: string; name: string; price: number }[];
  uniqueId?: string;
  comment?: string;
  /**
   * Stable server-side line identity for this cart line.
   *
   * For a line loaded from an existing order this is the value persisted on
   * the invoice row (`POS Invoice Item-reservation_line_key`); for a line
   * added in this session it is the locally generated `uniqueId`, which the
   * server then persists. Either way the SAME string is sent back on every
   * subsequent `sync_order`, which is what lets the backend see a quantity
   * change as a delta on an existing line rather than as a remove + add
   * (B02b). Never derive it from the invoice child row's `name`.
   */
  reservationLineKey?: string;
  /**
   * The real POS Invoice Item child-table row `name` for a line loaded from
   * an already-saved/printed invoice (via `loadTableOrder`) — undefined for
   * a line only staged locally and not yet synced to the server. This is
   * the authoritative selector `reduce_order_item_qty` matches on for an
   * IMMEDIATE reduce-and-notify action taken right after a fresh load;
   * unlike `reservationLineKey`, it is NOT safe to carry across an
   * intervening `sync_order` save (the child row is regenerated then) — only
   * use it against data just returned by `loadTableOrder`/`getTableOrder`.
   * `id`/`uniqueId` are locally-derived keys (item_code + variant/addons)
   * and must never be sent to that API as the row selector.
   */
  invoiceItemName?: string;
}

export interface PaymentMode {
  id: string;
  name: string;
  enabled: boolean;
}

export interface Category {
  name: string;
  label: string;
  icon?: string;
}

export interface Order {
  id: string;
  cartId: string;
  customerId?: string;
  paymentModeId: string;
  paymentMode: string;
  orderType: OrderType;
  status: 'pending' | 'paid' | 'preparing' | 'ready' | 'completed' | 'cancelled';
  totalAmount: number;
  paidAmount: number;
  createdAt: string;
  updatedAt: string;
}

interface CartTotals {
  subtotal: number;
  tax: number;
  total: number;
  itemCount: number;
}

interface Aggregator {
  customer: string;
}

interface POSState {
  menuItems: MenuItem[];
  categories: Category[];
  activeOrders: OrderItem[];
  selectedCategory: string;
  selectedTable: string | null;
  selectedRoom: string | null;
  searchQuery: string;
  selectedCustomer: Customer | null;
  customerSource: CustomerSource;
  selectedOrderType: OrderType;
  quickFilter: 'all' | 'special';
  selectedItem: MenuItem | null;
  cartId: string | null;
  loading: boolean;
  menuLoading: boolean;
  orderLoading: boolean;
  profileLoading: boolean;
  error: string | null;
  paymentModes: string[];
  orders: Order[];
  selectedAggregator: Aggregator | null;
  currency: string;
  currencySymbol: string | null;
  isUpdatingOrder: boolean;
  /** Order type the invoice had when it was opened for editing; null for new orders. */
  originalOrderType: OrderType | null;
  orderId: string | null;
  posProfile: PosProfileCombined | null;
  customerGroups: string[];
  territories: string[];
  tableOrder: TableOrder | null;
  isInitializing: boolean;
  orderComment: string;
  noOfPax: number;
  lastModifiedTime: string | null;
  /** The invoice in the cart as the server last returned it; null for an unsent order. */
  savedInvoice: SavedInvoice | null;
  /** Set when a cart switched to Dine In still needs a table, so picking one keeps its lines. */
  carryCartToTable: boolean;
  /** True while an order is being sent; the cart cannot be edited then. */
  isSending: boolean;
  /** True while a bill is being paid: no cart edits, and screens must not close the payment (Back, Escape). */
  isPaying: boolean;
  /** The last payment taken, so its change stays on screen until the next item is added. */
  lastPayment: { invoice: string; change: number } | null;
  /** Why the last menu load failed. Unlike `error` nothing else writes it. */
  menuError: string | null;
  /**
   * Voluntarily-triggered POS Closing dialog (Header menu "Close Shift"),
   * distinct from POSOpeningProvider's own forced-closure blocking states.
   * Read by POSOpeningProvider's normal-render branch so the dialog can be
   * shown as an overlay without unmounting the app underneath it.
   */
  showVoluntaryClosing: boolean;
}

interface POSStore extends POSState {
  /** `background` keeps the shown menu and errors as they are until the new menu arrives. */
  fetchMenuItems: (opts?: { background?: boolean }) => Promise<void>;
  fetchAggregatorMenu: (aggregator: string, opts?: { background?: boolean }) => Promise<void>;
  /** Drops a table order still loading, before the cart gets another bill. */
  cancelTableLoad: () => void;
  fetchCategories: () => Promise<void>;
  fetchPaymentModes: () => Promise<void>;
  addToOrder: (item: OrderItem) => Promise<void>;
  /** Replaces the cart with the rows of a saved invoice, keeping each row's line identity. */
  loadOrderItems: (rows: POSInvoiceItem[]) => void;
  /**
   * Opens a saved invoice for editing. `table`/`room` override the invoice's
   * own, for a table that is a merged partner of the invoice's table.
   */
  loadSavedInvoice: (doc: POSInvoice, at?: { table?: string | null; room?: string | null }) => void;
  /**
   * Changes the order type without losing the cart. Loads the new menu first and
   * re-prices the lines; lines that are not on it wait for `confirm`.
   * Pass `aggregator` to switch to (or between) aggregators.
   */
  switchOrderTypeKeepingCart: (type: OrderType, opts?: { aggregator?: string }) => Promise<OrderTypeSwitch>;
  removeFromOrder: (uniqueId: string) => Promise<void>;
  updateQuantity: (uniqueId: string, quantity: number) => Promise<void>;
  clearOrder: () => Promise<void>;
  setSelectedCategory: (category: string) => void;
  setSearchQuery: (query: string) => void;
  setSelectedCustomer: (customer: Customer | null) => void;
  setSelectedTable: (table: string | null, room: string | null, doNotLoadOrder?: boolean) => void;
  setSelectedOrderType: (type: OrderType) => void;
  /** Change the order type of the invoice being edited without leaving update mode (Enable Order Type Edit). */
  changeOrderTypeOnUpdate: (type: OrderType) => void;
  /** Preselect the profile's default customer for the current order type (new, non-manual orders only). */
  applyAutoCustomer: () => void;
  setQuickFilter: (filter: 'all' | 'special') => void;
  setSelectedItem: (item: MenuItem | null) => void;
  initializeCart: () => Promise<void>;
  processPayment: (paymentMode: string, amount: number) => Promise<void>;
  updateOrderStatus: (orderId: string, status: Order['status']) => Promise<void>;
  fetchPosProfile: () => Promise<void>;
  fetchCustomerGroups: () => Promise<void>;
  fetchTerritories: () => Promise<void>;
  fetchCurrencySymbol: () => Promise<void>;
  getCartTotals: () => CartTotals;
  itemExistsInCart: (uniqueId: string) => boolean;
  validateQuantity: (quantity: number) => boolean;
  getItemPrice: (item: OrderItem) => number;
  getItemQuantityFromCart: (item: MenuItem) => number;
  loadTableOrder: (table: string) => Promise<void>;
  clearTableOrder: () => void;
  isMenuInteractionDisabled: () => boolean;
  isOrderInteractionDisabled: () => boolean;
  initializeApp: () => Promise<void>;
  setOrderForUpdate: (orderId: string | null) => void;
  resetOrderState: () => void;
  setSelectedAggregator: (aggregator: Aggregator | null) => void;
  setOrderComment: (comment: string) => void;
  setNoOfPax: (pax: number) => void;
  /**
   * Updates only the comment/note on an existing cart line, leaving quantity
   * and everything else untouched. Additive — used by the Captain order
   * screen (`pos/src/captain`) to support note-only edits on already-sent
   * items without going through the full `ProductDialog` edit flow (which
   * removes+re-adds the line and would also expose variant/addon controls
   * that don't apply to a sent item). Does not affect existing Cashier
   * `OrderPanel`/`ProductDialog` behavior, which never calls this.
   */
  updateItemComment: (uniqueId: string, comment: string) => void;
  setShowVoluntaryClosing: (show: boolean) => void;
}

const generateUniqueId = (item: OrderItem): string => {
  const variantId = item.selectedVariant?.id || 'default';
  const addonIds = item.selectedAddons?.map(addon => addon.id).sort().join('-') || 'no-addons';
  return `${item.id}-${variantId}-${addonIds}`;
};

/** True when both lines are the same item with the same options, ignoring the note. */
const isSameItem = (a: OrderItem, b: OrderItem): boolean => generateUniqueId(a) === generateUniqueId(b);

const calculateItemPrice = (item: OrderItem): number => {
  const basePrice = item.selectedVariant?.price || item.price;
  const addonsTotal = item.selectedAddons?.reduce((sum, addon) => sum + addon.price, 0) || 0;
  return basePrice + addonsTotal;
};

/**
 * Maps the rows of a saved/printed invoice to cart lines.
 *
 * Two rows of the same item would otherwise share a generated `uniqueId`, so
 * the quantity controls would change both lines. A duplicate takes its own
 * persisted `reservation_line_key` when that key is free, else a suffixed id.
 */
export const invoiceRowsToCartItems = (rows: POSInvoiceItem[]): OrderItem[] => {
  const usedUniqueIds = new Set<string>();
  return rows.map((item, index) => {
    const orderItem = {
      id: item.item_code,
      name: item.item_name,
      price: item.rate,
      quantity: item.qty,
      amount: item.amount,
      image: item.image || null,
      item: item.item_code,
      item_name: item.item_name,
      item_image: null,
      course: '',
      description: item.description || '',
      special_dish: 0 as 0 | 1,
      tax_rate: 0,
      comment: item.comment || '',
      invoiceItemName: item.name,
    };
    const generatedId = generateUniqueId(orderItem as OrderItem);
    let uniqueId = generatedId;
    if (usedUniqueIds.has(generatedId)) {
      const persistedKey = item.reservation_line_key;
      uniqueId = persistedKey && !usedUniqueIds.has(persistedKey)
        ? persistedKey
        : `${generatedId}-${index}`;
    }
    usedUniqueIds.add(uniqueId);
    return {
      ...orderItem,
      uniqueId,
      // Prefer the key the server already persisted for this row, so
      // the identity survives the round trip byte-for-byte. Only a
      // legacy row saved before the key was persisted falls back to
      // the locally regenerated uniqueId (the server then adopts it —
      // see ury_order.py::_align_line_keys).
      reservationLineKey: item.reservation_line_key || uniqueId,
    } as OrderItem;
  });
};

const toRestaurantMenuItem = (item: any): MenuItem => {
  // Typed separately: `item_image` is carried on top of the MenuItem fields.
  const menuItem = {
    id: item.item,
    name: item.item_name,
    image: item.item_image || null,
    price: typeof item.rate === 'string' ? parseFloat(item.rate) : item.rate || 0,
    item: item.item,
    item_name: item.item_name,
    item_image: item.item_image,
    course: item.course,
    course_label: item.course_label || item.course,
    description: item.description || '',
    special_dish: item.special_dish || 0,
    tax_rate: 0,
  };
  return menuItem;
};

const toAggregatorMenuItem = (item: any): MenuItem => ({
  ...item,
  id: item.item,
  name: item.item_name,
  image: item.item_image || null,
  price: typeof item.rate === 'string' ? parseFloat(item.rate) : item.rate || 0,
  category: item.course
});

/** Prices the lines from `menu`; a line whose item or option is not on it is `removed`. */
export const repriceLines = (lines: OrderItem[], menu: MenuItem[]) => {
  const byCode = new Map(menu.map(item => [item.id, item]));
  const kept: OrderItem[] = [];
  const removed: OrderItem[] = [];
  lines.forEach(line => {
    // A line already on the saved bill stays valid when its item leaves the menu
    // (closed course, other price list); the server has the last word.
    const drop = () => (line.invoiceItemName ? kept : removed).push(line);
    const match = byCode.get(line.id);
    const variant = line.selectedVariant ? byCode.get(line.selectedVariant.id) : undefined;
    const addons = line.selectedAddons?.map(addon => byCode.get(addon.id));
    if (!match || (line.selectedVariant && !variant) || addons?.some(addon => !addon)) {
      drop();
      return;
    }
    kept.push({
      ...line,
      price: match.price,
      course: match.course,
      course_label: match.course_label,
      ...(line.selectedVariant && variant
        ? { selectedVariant: { ...line.selectedVariant, price: variant.price } }
        : {}),
      ...(line.selectedAddons && addons
        ? { selectedAddons: line.selectedAddons.map((addon, i) => ({ ...addon, price: addons[i]!.price })) }
        : {}),
    });
  });
  return { kept, removed };
};

/** The menu that prices an order of this type. */
export async function loadOrderMenu(
  profile: string,
  room: string | null,
  type: OrderType,
  aggregator?: string | null,
): Promise<MenuItem[]> {
  return type === 'Aggregators' && aggregator
    ? (await getAggregatorMenu(aggregator)).map(toAggregatorMenuItem)
    : (await getRestaurantMenu(profile, room, type)).map(toRestaurantMenuItem);
}

type SnapshotSource = Pick<
  POSState,
  'activeOrders' | 'selectedOrderType' | 'selectedTable' | 'selectedCustomer' | 'selectedAggregator' | 'noOfPax' | 'orderComment'
>;

export const takeCartSnapshot = (state: SnapshotSource): CartSnapshot => ({
  // Later lines are not on the bill, so they are not unsent changes to it.
  lines: linesToSend(state.activeOrders)
    .map(line => ({
      key: line.uniqueId || generateUniqueId(line),
      item: line.id,
      qty: line.quantity,
      comment: line.comment || '',
    }))
    .sort((a, b) => a.key.localeCompare(b.key)),
  orderType: state.selectedOrderType,
  table: state.selectedTable,
  customer: (state.selectedOrderType === 'Aggregators'
    ? state.selectedAggregator?.customer
    : state.selectedCustomer?.id) || null,
  pax: state.noOfPax,
  comment: state.orderComment,
});

/** Unsent changes: any line on a new order, any difference from the snapshot on a saved one. */
export const isCartDirty = (state: SnapshotSource & Pick<POSState, 'savedInvoice'>): boolean =>
  state.savedInvoice
    ? JSON.stringify(takeCartSnapshot(state)) !== JSON.stringify(state.savedInvoice.snapshot)
    : state.activeOrders.length > 0;

/** A merged bill's lines cannot be edited (print, pay and unmerge stay available). */
export const isCartLocked = (state: Pick<POSState, 'savedInvoice'>): boolean =>
  Boolean(state.savedInvoice?.mergedInvoice);

/** Says why and returns true when the cart must not be edited now. */
const refuseCartEdit = (state: Pick<POSState, 'savedInvoice' | 'isSending' | 'isPaying'>): boolean => {
  const reason = state.isPaying
    ? 'errors.payment_in_progress'
    : state.isSending
      ? 'errors.send_in_progress'
      : isCartLocked(state) ? 'errors.merged_bill_locked' : null;
  if (reason) showToast.error(t(reason));
  return reason !== null;
};

// Only the latest table load may write the order.
let tableRequest = 0;
// A table answer older than an order type change applies only if it still fits.
let typeChange = 0;

// Only the latest menu request may write the menu, so a slow response cannot
// put another order type's prices back.
let menuRequest = 0;

export const usePOSStore = create<POSStore>((set, get) => ({
  menuItems: [],
  categories: [],
  activeOrders: [],
  selectedCategory: '',
  selectedTable: null,
  selectedRoom: null,
  searchQuery: '',
  selectedCustomer: null,
  customerSource: 'auto' as CustomerSource,
  selectedOrderType: DEFAULT_ORDER_TYPE as OrderType,
  quickFilter: "all",
  selectedItem: null,
  cartId: null,
  loading: false,
  menuLoading: false,
  orderLoading: false,
  profileLoading: false,
  error: null,
  paymentModes: ['Cash'],
  orders: [],
  posProfile: null,
  customerGroups: [],
  territories: [],
  selectedAggregator: null,
  currency: siteCurrencyCode() || storage.getItem('currency') || 'INR',
  currencySymbol: storage.getItem('currencySymbol') || null,
  tableOrder: null,
  isInitializing: true,
  isUpdatingOrder: false,
  originalOrderType: null,
  orderId: null,
  showVoluntaryClosing: false,
  orderComment: '',
  noOfPax: 1,
  lastModifiedTime: null,
  savedInvoice: null,
  carryCartToTable: false,
  isSending: false,
  isPaying: false,
  lastPayment: null,
  menuError: null,

  initializeApp: async () => {
    try {
      set({ isInitializing: true, error: null });
      
      const [profileResult, menuResult, categoriesResult, paymentModesResult] = await Promise.allSettled([
        get().fetchPosProfile(),
        get().fetchMenuItems(),
        get().fetchCategories(),
        get().fetchPaymentModes()
      ]);

      if (profileResult.status === 'rejected' || 
          menuResult.status === 'rejected' || 
          categoriesResult.status === 'rejected' ||
          paymentModesResult.status === 'rejected') {
        set({ 
          error: 'Failed to initialize app. Please refresh the page.',
          isInitializing: false 
        });
        return;
      }

      set({ isInitializing: false });
    } catch (error) {
      set({ 
        error: 'Failed to initialize app. Please refresh the page.',
        isInitializing: false 
      });
    }
  },

  fetchPosProfile: async () => {
    try {
      let currencySymbolHandled = false;
      const cached = sessionStorage.getItem('posProfile');
      if (cached) {
        const profile = JSON.parse(cached);
        if (profile && profile.country && 'custom_invoice_warning_time' in profile && 'custom_pos_mode' in profile && !profileLacksDefaultCustomerConfig(profile) && profile.enable_payment_without_printing !== undefined) {
          // Stale-while-revalidate: populate state from the cache immediately so
          // the UI stays responsive, then fall through and revalidate against
          // the server so desk configuration changes take effect on reload.
          set({
            posProfile: profile,
            profileLoading: false,
            currency: profile.currency || siteCurrencyCode() || 'INR'
          });
          get().applyAutoCustomer();
          if (!storage.getItem('currencySymbol')) {
            currencySymbolHandled = true;
            get().fetchCurrencySymbol();
          }
        }
      }

      if (!get().posProfile) {
        set({ profileLoading: true, error: null });
      }
      const combinedProfile = await getCombinedPosProfile();

      sessionStorage.setItem('posProfile', JSON.stringify(combinedProfile));
      set({
        posProfile: combinedProfile,
        profileLoading: false,
        currency: combinedProfile.currency || siteCurrencyCode() || 'INR'
      });
      get().applyAutoCustomer();

      if (!currencySymbolHandled && !storage.getItem('currencySymbol')) {
        await get().fetchCurrencySymbol();
      }
    } catch (error) {
      console.error('Error fetching POS profile:', error);
      set({
        error: 'Failed to fetch POS profile',
        profileLoading: false
      });
    }
  },

  fetchCurrencySymbol: async () => {
    try {
      const currency = get().currency;
      const response = await getCurrencyInfo(currency);
      const symbol = currencyDisplaySymbol(currency, response.symbol);
      
      set({ currencySymbol: symbol });
      storage.setItem('currencySymbol', symbol);
    } catch (error) {
      console.error('Error fetching currency symbol:', error);
      const fb = currencyDisplaySymbol(get().currency);
      set({ currencySymbol: fb });
      storage.setItem('currencySymbol', fb);
    }
  },

  fetchMenuItems: async (opts) => {
    const { posProfile, selectedOrderType, isUpdatingOrder, originalOrderType } = get();
    // An edited invoice whose type changed is priced from the new order type's menu, not the table's room menu.
    const leftDineIn = isUpdatingOrder && selectedOrderType !== 'Dine In' && selectedOrderType !== originalOrderType;
    const selectedRoom = leftDineIn ? null : get().selectedRoom;
    if (selectedOrderType === 'Aggregators') {
      // Aggregator orders are priced from the aggregator's menu, never the restaurant's.
      const aggregator = get().selectedAggregator?.customer;
      if (aggregator) {
        return opts?.background
          ? get().fetchAggregatorMenu(aggregator, opts)
          : get().fetchAggregatorMenu(aggregator);
      }
      menuRequest++;
      set({ menuItems: [], menuLoading: false });
      return;
    }
    if (!posProfile?.branch) return;

    // A background refresh never supersedes another request, only the reverse.
    const background = Boolean(opts?.background) && get().menuItems.length > 0;
    const request = background ? menuRequest : ++menuRequest;
    try {
      if (!background) set({ menuLoading: true, error: null, menuError: null });
      const items = await getRestaurantMenu(posProfile.name, selectedRoom, selectedOrderType);
      if (request !== menuRequest) return;
      set({ menuItems: items.map(toRestaurantMenuItem) });
    } catch (error) {
      if (request !== menuRequest) return;
      if (!background) set({ error: 'Failed to load menu items', menuError: 'Failed to load menu items' });
      console.error('Error loading menu items:', error);
    } finally {
      if (!background && request === menuRequest) set({ menuLoading: false });
    }
  },

  fetchAggregatorMenu: async (aggregator, opts) => {
    const background = Boolean(opts?.background) && get().menuItems.length > 0;
    const request = background ? menuRequest : ++menuRequest;
    try {
      if (!background) set({ menuLoading: true, error: null, menuError: null });
      const items = await getAggregatorMenu(aggregator);
      if (request !== menuRequest) return;
      set({ menuItems: items.map(toAggregatorMenuItem), ...(background ? {} : { menuLoading: false }) });
    } catch (error) {
      if (request !== menuRequest) return;
      if (!background) {
        set({ error: 'Failed to load aggregator menu', menuError: 'Failed to load aggregator menu', menuLoading: false });
      }
      console.error('Error loading aggregator menu:', error);
    }
  },

  fetchCategories: async () => {
    try {
      const cached = sessionStorage.getItem('menuCategories');
      if (cached) {
        const categories = JSON.parse(cached);
        set({ categories });
        return;
      }

      const courses = await getMenuCourses();
      sessionStorage.setItem('menuCategories', JSON.stringify(courses));
      set({ categories: courses });
    } catch (error) {
      set({ error: 'Failed to load menu categories' });
      throw error;
    }
  },

  fetchPaymentModes: async () => {
    try {
      const modes = await getPaymentModes();
      // An unchanged list keeps its identity: screens refetch it on every mount.
      if (JSON.stringify(modes) !== JSON.stringify(get().paymentModes)) set({ paymentModes: modes });
    } catch (error) {
      console.error('Failed to fetch payment modes:', error);
    }
  },

  initializeCart: async () => {
    set({ cartId: uuidv4() });
  },

  addToOrder: async (item: OrderItem) => {
    if (refuseCartEdit(get())) return;
    if (get().lastPayment) set({ lastPayment: null });
    try {
      if (!get().validateQuantity(item.quantity)) {
        throw new CartError(`Quantity must be between ${MIN_QUANTITY} and ${MAX_QUANTITY}`);
      }

      // The note is part of a line's identity: the same item with another note is its own line.
      const note = item.comment || '';
      const existingItemIndex = get().activeOrders.findIndex(
        orderItem => isSameItem(orderItem, item) && (orderItem.comment || '') === note
          && Boolean(orderItem.fireLater) === Boolean(item.fireLater)
      );

      if (existingItemIndex !== -1) {
        const existingItem = get().activeOrders[existingItemIndex];
        const newQuantity = existingItem.quantity + item.quantity;

        if (!get().validateQuantity(newQuantity)) {
          throw new CartError(`Cannot add item. Total quantity would exceed ${MAX_QUANTITY}`);
        }

        const newOrders = [...get().activeOrders];
        newOrders[existingItemIndex] = {
          ...existingItem,
          quantity: newQuantity
        };
        
        set({ activeOrders: newOrders });
      } else {
        const taken = new Set(
          get().activeOrders.flatMap(line => [line.uniqueId, line.reservationLineKey])
        );
        const baseId = generateUniqueId(item);
        const uniqueId = taken.has(baseId) ? `${baseId}-${uuidv4().slice(0, 8)}` : baseId;
        const lineKey = item.reservationLineKey && !taken.has(item.reservationLineKey)
          ? item.reservationLineKey
          : uniqueId;
        const newOrders = [
          ...get().activeOrders,
          // A brand-new cart line owns its identity from creation: the
          // server persists this key on the invoice row and we echo it back
          // on every later sync (see OrderItem.reservationLineKey).
          { ...item, uniqueId, reservationLineKey: lineKey },
        ];
        set({ activeOrders: newOrders });
      }
    } catch (error) {
      if (error instanceof CartError) {
        set({ error: error.message });
      } else {
        set({ error: 'Failed to add item to cart' });
      }
    }
  },

  loadOrderItems: (rows: POSInvoiceItem[]) => {
    set({ activeOrders: invoiceRowsToCartItems(rows) });
  },

  loadSavedInvoice: (doc, at) => {
    const prev = get();
    const orderType = (doc.order_type as OrderType) || prev.selectedOrderType;
    const table = (at?.table !== undefined ? at.table : doc.restaurant_table) || null;
    const room = (at?.room !== undefined ? at.room : doc.custom_restaurant_room) || null;
    const aggregator = orderType === 'Aggregators' ? doc.customer : null;
    const cart = {
      activeOrders: doc.docstatus
        ? invoiceRowsToCartItems(doc.items || [])
        : withLater(invoiceRowsToCartItems(doc.items || []), doc.name),
      selectedOrderType: orderType,
      selectedTable: table,
      selectedCustomer: doc.customer
        ? { id: doc.customer, name: doc.customer_name, phone: doc.mobile_number }
        : null,
      selectedAggregator: aggregator ? { customer: aggregator } : null,
      noOfPax: Number(doc.no_of_pax) || 1, // the field is text, so "0" is truthy
      orderComment: doc.custom_comments || '',
    };

    set({
      // The change of another bill must not stand beside this one.
      ...(prev.lastPayment && prev.lastPayment.invoice !== doc.name ? { lastPayment: null } : {}),
      ...cart,
      customerSource: 'order',
      originalOrderType: orderType,
      selectedRoom: room,
      tableOrder: table ? { message: doc } : null,
      isUpdatingOrder: true,
      orderId: doc.name,
      lastModifiedTime: doc.modified || null,
      carryCartToTable: false,
      selectedItem: null,
      error: null,
      ...(doc.name !== prev.orderId ? { searchQuery: '' } : {}),
      savedInvoice: {
        name: doc.name,
        orderType,
        customer: doc.customer,
        table,
        room,
        printed: Number(doc.invoice_printed) === 1,
        changedAfterPrint:
          Number((doc as { custom_bill_changed_after_print?: number }).custom_bill_changed_after_print) === 1,
        rider: (doc as { custom_delivery_rider?: string | null }).custom_delivery_rider || null,
        docstatus: doc.docstatus || 0,
        status: doc.status,
        netTotal: doc.net_total ?? doc.total,
        totalTaxes: doc.total_taxes_and_charges ?? 0,
        grandTotal: doc.grand_total,
        roundedTotal: doc.rounded_total,
        discountPercentage: doc.additional_discount_percentage ?? 0,
        discountAmount: doc.discount_amount ?? 0,
        mergedInvoice: doc.custom_merged_pos_invoice || null,
        mergedTotal: doc.custom_merged_total ?? 0,
        mergedTables: doc.custom_merged_tables || null,
        splitGroup: doc.custom_split_group || null,
        splitFrom: doc.custom_split_from || null,
        modified: doc.modified || null,
        snapshot: takeCartSnapshot(cart),
      },
    });

    // Reload the menu only when it is priced differently from the one on screen.
    if (aggregator) {
      // The same aggregator under another order type has the restaurant menu on screen.
      if (aggregator !== prev.selectedAggregator?.customer || prev.selectedOrderType !== 'Aggregators') {
        get().fetchAggregatorMenu(aggregator);
      }
    } else if (orderType !== prev.selectedOrderType || room !== prev.selectedRoom) {
      get().fetchMenuItems();
    }
  },

  switchOrderTypeKeepingCart: async (type, opts) => {
    const start = get();
    const refused = (blocked: OrderTypeSwitch['blocked']): OrderTypeSwitch =>
      ({ applied: false, removed: [], blocked, confirm: () => false });
    const sameAggregator = type !== 'Aggregators'
      || !opts?.aggregator
      || opts.aggregator === start.selectedAggregator?.customer;
    if (type === start.selectedOrderType && sameAggregator) {
      return { applied: true, removed: [], confirm: () => true };
    }
    if (start.isUpdatingOrder && type !== start.selectedOrderType && !start.posProfile?.edit_order_type) {
      return refused('locked');
    }
    if (isCartLocked(start)) return refused('merged');

    const aggregator = type === 'Aggregators' ? opts?.aggregator || null : null;
    // A saved bill that returns to Dine In gets its own room menu back.
    const room = type === 'Dine In' && (!start.isUpdatingOrder || start.originalOrderType === 'Dine In')
      ? start.selectedRoom
      : null;

    // No aggregator yet: there is no menu to price from until one is picked.
    let menu: MenuItem[] | null = null;
    const request = ++menuRequest;
    if (type !== 'Aggregators' || aggregator) {
      const profile = start.posProfile;
      if (!profile?.branch) return refused('menu_failed');
      set({ menuLoading: true, error: null });
      try {
        menu = aggregator
          ? (await getAggregatorMenu(aggregator)).map(toAggregatorMenuItem)
          : (await getRestaurantMenu(profile.name, room, type)).map(toRestaurantMenuItem);
      } catch (error) {
        console.error('Error loading menu items:', error);
        if (request !== menuRequest) return refused('superseded');
        // Not `menuError`: the menu on screen is still good and must keep refreshing.
        set({ error: 'Failed to load menu items', menuLoading: false });
        return refused('menu_failed');
      }
      if (request !== menuRequest) return refused('superseded');
    }
    set({ menuLoading: false });

    const reprice = () => (menu
      ? repriceLines(get().activeOrders, menu)
      : { kept: get().activeOrders, removed: [] as OrderItem[] });
    const shown = reprice().removed;

    const apply = (): boolean => {
      const state = get();
      if (
        request !== menuRequest
        || state.orderId !== start.orderId
        || state.selectedOrderType !== start.selectedOrderType
      ) return false;
      const { kept, removed } = reprice();
      // A line added since the question was asked must not be dropped unseen.
      if (removed.some(line => !shown.some(s => s.uniqueId === line.uniqueId))) return false;
      typeChange++;
      // A menu refresh started before this must not put the old type's prices back.
      menuRequest++;

      set({
        menuError: null,
        activeOrders: kept,
        menuItems: menu ?? [],
        selectedAggregator: aggregator ? { customer: aggregator } : null,
      });

      if (state.isUpdatingOrder) {
        // Same rules as changeOrderTypeOnUpdate: the table stays in the store so
        // switching back restores it, and the send omits it.
        set({
          selectedOrderType: type,
          ...(state.selectedOrderType === 'Aggregators' && type !== 'Aggregators'
            ? { selectedCustomer: resolveDefaultCustomer(type, state.posProfile) }
            : {}),
          ...(type === 'Dine In' && state.originalOrderType !== 'Dine In'
            ? { selectedTable: null, selectedRoom: null }
            : {}),
        });
        return true;
      }

      const leftDineIn = state.selectedOrderType === 'Dine In' && type !== 'Dine In';
      set({
        selectedOrderType: type,
        ...(leftDineIn
          ? { selectedTable: null, selectedRoom: null, tableOrder: null, orderId: null, lastModifiedTime: null }
          : {}),
        ...(state.customerSource === 'auto'
          ? { selectedCustomer: resolveDefaultCustomer(type, state.posProfile) }
          : {}),
        carryCartToTable: type === 'Dine In' && !state.selectedTable && kept.length > 0,
      });
      return true;
    };

    if (shown.length > 0) return { applied: false, removed: shown, confirm: apply };
    const applied = apply();
    return { applied, removed: [], blocked: applied ? undefined : 'superseded', confirm: () => applied };
  },

  removeFromOrder: async (uniqueId: string) => {
    // A later line is not on the bill, so even a locked bill can drop it.
    const later = get().activeOrders.some(item => item.uniqueId === uniqueId && item.fireLater);
    if (!(later && !get().isSending && !get().isPaying) && refuseCartEdit(get())) return;
    try {
      const newOrders = get().activeOrders.filter(item => item.uniqueId !== uniqueId);
      set({ activeOrders: newOrders });
    } catch (error) {
      set({ error: 'Failed to remove item from cart' });
    }
  },

  updateQuantity: async (uniqueId: string, quantity: number) => {
    if (refuseCartEdit(get())) return;
    try {
      if (!get().validateQuantity(quantity)) {
        throw new CartError(`Quantity must be between ${MIN_QUANTITY} and ${MAX_QUANTITY}`);
      }

      const newOrders = get().activeOrders.map(item =>
        item.uniqueId === uniqueId ? { ...item, quantity } : item
      );
      set({ activeOrders: newOrders });
    } catch (error) {
      if (error instanceof CartError) {
        set({ error: error.message });
      } else {
        set({ error: 'Failed to update quantity' });
      }
    }
  },

  updateItemComment: (uniqueId: string, comment: string) => {
    if (refuseCartEdit(get())) return;
    const newOrders = get().activeOrders.map(item =>
      item.uniqueId === uniqueId ? { ...item, comment } : item
    );
    set({ activeOrders: newOrders });
  },

  clearOrder: async () => {
    if (refuseCartEdit(get())) return;
    try {
      set({ activeOrders: [] });
    } catch (error) {
      set({ error: 'Failed to clear cart' });
    }
  },

  setSelectedCategory: (category) => set({ selectedCategory: category }),
  setSearchQuery: (query) => set({ searchQuery: query }),
  setSelectedCustomer: (customer) => set({ selectedCustomer: customer, customerSource: 'manual' }),
  applyAutoCustomer: () => {
    const { isUpdatingOrder, customerSource, selectedOrderType, posProfile } = get();
    if (isUpdatingOrder || customerSource !== 'auto') return;
    set({ selectedCustomer: resolveDefaultCustomer(selectedOrderType, posProfile) });
  },
  setSelectedTable: (table: string | null, room: string | null, doNotLoadOrder: boolean = false) => {
    const tableChanged = table !== get().selectedTable;
    // A different table is a new order context: drop the previous menu search.
    set({ selectedTable: table, selectedRoom: room, ...(tableChanged ? { searchQuery: '' } : {}) });
    if (table ) {
      // An invoice being edited keeps its own cart; never replace it with the table's order.
      if (!doNotLoadOrder && !get().isUpdatingOrder)
        get().loadTableOrder(table);
    } else {
      get().clearTableOrder();
    }
    if (room) {
      get().fetchMenuItems();
    }
  },
  setSelectedOrderType: (type) => {
    const { fetchMenuItems, isUpdatingOrder, customerSource, posProfile } = get();

    // Re-resolve the default customer only while it is auto-set on a new order.
    // A manual pick, a customer loaded from an existing order, and any customer
    // on an order being updated are never touched. Aggregators resolve to null
    // (the aggregator flow owns its customer).
    const followDefault = !isUpdatingOrder && customerSource === 'auto';

    typeChange++;
    set({ 
      activeOrders: [],
      selectedOrderType: type,
      isUpdatingOrder: false,
      orderId: null,
      savedInvoice: null,
      carryCartToTable: false,
      searchQuery: '',
      ...(followDefault ? { selectedCustomer: resolveDefaultCustomer(type, posProfile) } : {}),
    });
    
    fetchMenuItems();
  },
  changeOrderTypeOnUpdate: (type) => {
    const { isUpdatingOrder, fetchMenuItems, selectedOrderType, posProfile, originalOrderType } = get();
    if (!isUpdatingOrder) return;
    const leavingAggregators = selectedOrderType === 'Aggregators' && type !== 'Aggregators';
    // Unlike setSelectedOrderType this keeps isUpdatingOrder/orderId so the
    // save goes to the existing invoice with the new order_type.
    // The table/room stay in the store (so switching back to Dine In restores
    // them) but are not used while the type is not Dine In: OrderPanel omits
    // them from the save, so the server releases the table, and
    // fetchMenuItems ignores the room.
    set({
      selectedOrderType: type,
      // An Aggregators order's customer is the aggregator itself: drop it when
      // the order becomes another type and fall back to the profile default.
      ...(leavingAggregators
        ? { selectedAggregator: null, selectedCustomer: resolveDefaultCustomer(type, posProfile) }
        : {}),
      // An invoice that was not Dine In has no real table (at most a take-away
      // table): force an explicit table choice when it becomes Dine In.
      ...(type === 'Dine In' && originalOrderType !== 'Dine In'
        ? { selectedTable: null, selectedRoom: null }
        : {}),
    });
    if (type !== 'Aggregators') {
      fetchMenuItems();
    }
  },
  setQuickFilter: (filter) => set({ quickFilter: filter }),
  setSelectedItem: (item) => set({ selectedItem: item }),
  setSelectedAggregator: (aggregator) => set({ selectedAggregator: aggregator }),
  setOrderComment: (comment: string) => set({ orderComment: comment }),
  setNoOfPax: (pax: number) => set({ noOfPax: pax }),
  setShowVoluntaryClosing: (show: boolean) => set({ showVoluntaryClosing: show }),

  processPayment: async (paymentMode: string, amount: number) => {
    try {
      const { cartId, selectedCustomer, selectedOrderType } = get();
      
      const order: Order = {
        id: uuidv4(),
        cartId: cartId!,
        customerId: selectedCustomer?.id,
        paymentModeId: paymentMode,
        paymentMode,
        orderType: selectedOrderType,
        status: 'paid',
        totalAmount: amount,
        paidAmount: amount,
        createdAt: new Date().toISOString(),
        updatedAt: new Date().toISOString()
      };

      const newOrders = [...get().orders, order];
      set({ orders: newOrders });
      
      await get().clearOrder();
    } catch (error) {
      set({ error: (error as Error).message });
    }
  },

  updateOrderStatus: async (orderId: string, status: Order['status']) => {
    try {
      const newOrders = get().orders.map(order => 
        order.id === orderId 
          ? { ...order, status, updatedAt: new Date().toISOString() }
          : order
      );
      set({ orders: newOrders });
    } catch (error) {
      set({ error: (error as Error).message });
    }
  },

  fetchCustomerGroups: async () => {
    const cached = sessionStorage.getItem('customerGroups');
    if (cached) {
      set({ customerGroups: JSON.parse(cached) });
      return;
    }
    const groups = await getCustomerGroups();
    const names = groups.map((g: any) => g.name);
    set({ customerGroups: names });
    sessionStorage.setItem('customerGroups', JSON.stringify(names));
  },

  fetchTerritories: async () => {
    const cached = sessionStorage.getItem('territories');
    if (cached) {
      set({ territories: JSON.parse(cached) });
      return;
    }
    const terrs = await getCustomerTerritories();
    const names = terrs.map((t: any) => t.name);
    set({ territories: names });
    sessionStorage.setItem('territories', JSON.stringify(names));
  },

  getCartTotals: (): CartTotals => {
    const items = get().activeOrders;
    const itemCount = items.reduce((sum, item) => sum + item.quantity, 0);
    
    const subtotal = items.reduce((sum, item) => {
      const itemPrice = calculateItemPrice(item);
      return sum + (itemPrice * item.quantity);
    }, 0);

    const tax = items.reduce((sum, item) => {
      const itemPrice = calculateItemPrice(item);
      const taxRate = item.tax_rate || 0;
      return sum + (itemPrice * item.quantity * (taxRate / 100));
    }, 0);

    return {
      subtotal,
      tax,
      total: subtotal + tax,
      itemCount
    };
  },

  itemExistsInCart: (uniqueId: string): boolean => {
    return get().activeOrders.some(item => item.uniqueId === uniqueId);
  },

  validateQuantity: (quantity: number): boolean => {
    return !isNaN(quantity) && quantity >= MIN_QUANTITY && quantity <= MAX_QUANTITY;
  },

  getItemPrice: (item: OrderItem): number => {
    return calculateItemPrice(item);
  },

  getItemQuantityFromCart: (item: MenuItem): number => {
    // All lines of the item, whatever their notes.
    return get().activeOrders
      .filter(orderItem => isSameItem(orderItem, item as OrderItem))
      .reduce((sum, orderItem) => sum + orderItem.quantity, 0);
  },

  cancelTableLoad: () => {
    tableRequest++;
    set({ orderLoading: false });
  },

  loadTableOrder: async (table: string) => {
    const request = ++tableRequest;
    const typeAtStart = typeChange;
    try {
      set({ orderLoading: true, error: null });
      const response = await getTableOrder(table);
      if (request !== tableRequest) return;
      const order = response.message;
      // The type changed meanwhile: the answer is dropped if the cart has lines by now, or if
      // neither the table nor the order's type is the one on screen. (The captain screen sets
      // the table's type right after selecting it, and the saved order may carry another type.)
      if (
        typeChange !== typeAtStart
        && (get().activeOrders.length > 0
          || (get().selectedTable !== table && order?.order_type !== get().selectedOrderType))
      ) return;
      // Lines carried over from another order type that still needed this table.
      const carried = get().carryCartToTable ? get().activeOrders : [];
      if (order && order.name && order.items && order.items.length > 0) {
        get().loadSavedInvoice(order, { table, room: get().selectedRoom });
        set({ tableOrder: response });
        if (carried.length > 0) {
          // The table already has an order: its lines stay and the carried ones are added.
          const loaded = get().activeOrders;
          const taken = new Set(loaded.flatMap(line => [line.uniqueId, line.reservationLineKey]));
          set({
            activeOrders: [
              ...loaded,
              ...carried.map(line => {
                if (!taken.has(line.uniqueId) && !taken.has(line.reservationLineKey)) return line;
                const uniqueId = `${generateUniqueId(line)}-${uuidv4().slice(0, 8)}`;
                return { ...line, uniqueId, reservationLineKey: uniqueId };
              }),
            ],
          });
        }
      } else {
        const state = get();
        const orderCustomer = order && order.customer ? {
          id: order.customer,
          name: order.customer_name || order.customer,
          phone: order.mobile_number || '',
        } : null;
        // Entering an empty table: a saved (empty) order keeps its own customer, otherwise
        // preselect the default for the current order type (entering a table always reset
        // the customer before, so a previous table's pick never carries over).
        // Carried lines keep their own customer, pax and note unless the table has a customer.
        const keep = carried.length > 0 && !orderCustomer;
        set({
          tableOrder: order ? response : null,
          activeOrders: carried,
          savedInvoice: null,
          carryCartToTable: false,
          ...(orderCustomer
            ? { selectedCustomer: orderCustomer, customerSource: 'order' as CustomerSource }
            : keep && state.selectedCustomer
              ? {}
              : {
                  selectedCustomer: resolveDefaultCustomer(state.selectedOrderType, state.posProfile),
                  customerSource: 'auto' as CustomerSource,
                }),
          isUpdatingOrder: false,
          orderId: order?.name || null,
          noOfPax: keep ? state.noOfPax : Number(order?.no_of_pax) || 1,
          lastModifiedTime: order?.modified || null,
          orderComment: keep ? state.orderComment : order?.custom_comments || '',
        });
      }
    } catch (error) {
      if (
        request !== tableRequest
        || (typeChange !== typeAtStart && (get().selectedTable !== table || get().activeOrders.length > 0))
      ) return;
      const carrying = get().carryCartToTable;
      set({
        error: 'Failed to load table order',
        tableOrder: null,
        activeOrders: carrying ? get().activeOrders : [],
        // What the table holds is unknown: carried lines must not be sent to it.
        ...(carrying ? { selectedTable: null, selectedRoom: null } : {}),
        savedInvoice: null,
        selectedCustomer: null,
        customerSource: 'auto',
        isUpdatingOrder: false,
        orderId: null,
        noOfPax: 1,
        lastModifiedTime: null,
        orderComment: '',
      });
    } finally {
      if (request === tableRequest) set({ orderLoading: false });
    }
  },

  clearTableOrder: () => {
    const { selectedOrderType, posProfile } = get();
    tableRequest++;
    set({
      orderLoading: false,
      tableOrder: null,
      activeOrders: [],
      selectedCustomer: resolveDefaultCustomer(selectedOrderType, posProfile),
      customerSource: 'auto',
      isUpdatingOrder: false,
      orderId: null,
      noOfPax: 1,
      lastModifiedTime: null,
      orderComment: '',
      searchQuery: '',
      savedInvoice: null,
      carryCartToTable: false,
    });
  },

  setOrderForUpdate: (orderId: string | null) => {
    set({ 
      isUpdatingOrder: orderId !== null,
      orderId,
      originalOrderType: orderId !== null ? get().selectedOrderType : null,
      ...(get().savedInvoice?.name !== orderId ? { savedInvoice: null } : {}),
    });
  },

  resetOrderState: () => {
    const { fetchMenuItems, posProfile } = get();
    tableRequest++;

    set({
      selectedCustomer: resolveDefaultCustomer(DEFAULT_ORDER_TYPE, posProfile),
      customerSource: 'auto',
      selectedTable: null,
      selectedRoom: null,
      selectedAggregator: null,
      isUpdatingOrder: false,
      orderId: null,
      activeOrders: [],
      selectedItem: null,
      orderLoading: false,
      menuItems: [],
      error: null,
      selectedOrderType: DEFAULT_ORDER_TYPE,
      orderComment: '',
      noOfPax: 1,
      lastModifiedTime: null,
      searchQuery: '',
      savedInvoice: null,
      carryCartToTable: false,
    });

    fetchMenuItems();
  },

  isMenuInteractionDisabled: () => {
    const state = get();
    return state.menuLoading || state.profileLoading;
  },

  isOrderInteractionDisabled: () => {
    const state = get();
    return state.orderLoading;
  }
})); 

// In-place edits of a saved bill (not loads or resets) update its kept later lines.
usePOSStore.subscribe((state, prev) => {
  const saved = state.savedInvoice;
  if (saved && saved === prev.savedInvoice && saved.name === state.orderId && state.activeOrders !== prev.activeOrders) {
    saveLater(saved.name, state.activeOrders);
  }
});

/** Only unsent lines can be held back. */
export function setFireLater(uniqueId: string, fireLater: boolean): void {
  const state = usePOSStore.getState();
  if (refuseCartEdit(state)) return;
  usePOSStore.setState({
    activeOrders: state.activeOrders.map(line =>
      line.uniqueId === uniqueId && !line.invoiceItemName ? { ...line, fireLater } : line
    ),
  });
}

/** An unsent order, as held on the till. */
export interface NewOrderDraft {
  orderType: OrderType;
  table: string | null;
  room: string | null;
  customer: Customer | null;
  customerSource: CustomerSource;
  aggregator: Aggregator | null;
  pax: number;
  comment: string;
  lines: OrderItem[];
}

/** Replaces the cart with an unsent order, priced by `menu`. */
export function restoreNewOrder(draft: NewOrderDraft, menu: MenuItem[]): void {
  // Menu and table responses still in flight belong to the order being replaced.
  menuRequest++;
  tableRequest++;
  usePOSStore.setState({
    activeOrders: draft.lines,
    menuItems: menu,
    menuLoading: false,
    orderLoading: false,
    selectedOrderType: draft.orderType,
    selectedTable: draft.table,
    selectedRoom: draft.room,
    selectedCustomer: draft.customer,
    customerSource: draft.customerSource,
    selectedAggregator: draft.aggregator,
    noOfPax: draft.pax,
    orderComment: draft.comment,
    isUpdatingOrder: false,
    originalOrderType: null,
    orderId: null,
    savedInvoice: null,
    tableOrder: null,
    lastModifiedTime: null,
    carryCartToTable: false,
    searchQuery: '',
    selectedItem: null,
    error: null,
  });
}
