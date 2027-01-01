import { create } from 'zustand';
import { v4 as uuidv4 } from 'uuid';
import { storage, siteCurrencyCode, currencyDisplaySymbol } from '@ury/core';
import { showToast } from '@ury/ui';
// Subpath import: keeps this pure helper independent of tests that mock the '@ury/core' barrel.
import { resolveDefaultCustomer, profileLacksDefaultCustomerConfig } from '@ury/core/default-customer';
import { getRestaurantMenu, getAggregatorMenu, MenuItem as APIMenuItem } from '../lib/menu-api';
import { getCurrencyInfo, PosProfileCombined, getCombinedPosProfile } from '../lib/pos-profile-api';
import { getMenuCourses } from '../lib/menu-course-api';
import { getCustomerGroups, getCustomerTerritories } from '../lib/customer-api';
import { DEFAULT_ORDER_TYPE, OrderType } from '../data/order-types';
import { getTableOrder, POSInvoiceItem, TableOrder } from '../lib/order-api';
import { getPaymentModes } from '../lib/payment-api';
import { getItemAvailability, ItemAvailability } from '../lib/availability-api';
import { cartQtyByItem, cartQtyForItem, remainingHeadroom } from '../lib/cart-capacity';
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
  /** Quantity and note of the saved row, which the kitchen already has. */
  sentQty?: number;
  sentComment?: string;
  /** Split off a sent line and not yet sent itself. */
  unsent?: boolean;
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
  /**
   * Voluntarily-triggered POS Closing dialog (Header menu "Close Shift"),
   * distinct from POSOpeningProvider's own forced-closure blocking states.
   * Read by POSOpeningProvider's normal-render branch so the dialog can be
   * shown as an overlay without unmounting the app underneath it.
   */
  showVoluntaryClosing: boolean;
}

interface POSStore extends POSState {
  fetchMenuItems: () => Promise<void>;
  fetchAggregatorMenu: (aggregator: string) => Promise<void>;
  fetchCategories: () => Promise<void>;
  fetchPaymentModes: () => Promise<void>;
  /** Quantities the order being edited already holds on the server, by item_code. */
  savedQtyByItem: Record<string, number>;
  /**
   * Adds to the cart unless it would exceed the available stock; resolves to
   * whether it was added. `replaceUniqueId` swaps out an edited line, which
   * is kept when the new quantity is refused.
   */
  addToOrder: (item: OrderItem, replaceUniqueId?: string) => Promise<boolean>;
  /** Replaces the cart with the rows of a saved invoice, keeping each row's line identity. */
  loadOrderItems: (rows: POSInvoiceItem[]) => void;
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
  /** Runs the POS on this counter (POS Profile): settings, printing and payment modes. */
  selectCounter: (counter: string) => Promise<void>;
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
  setOrderForUpdate: (orderId: string | null, modified?: string | null) => void;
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

/**
 * Plates added to a sent line with a different note get their own line, so the
 * kitchen keeps cooking the sent ones as ordered. Returns the two lines, or null
 * if `edited` stays one line.
 */
const splitNotedPlates = (saved: OrderItem, edited: OrderItem): [OrderItem, OrderItem] | null => {
  const { sentQty, sentComment } = saved;
  if (!sentQty || edited.quantity <= sentQty || (edited.comment || '') === sentComment) return null;
  const key = `${edited.uniqueId}-${Date.now()}`;
  const { invoiceItemName: _row, sentQty: _qty, sentComment: _note, ...plate } = edited;
  return [
    { ...saved, quantity: sentQty, comment: sentComment },
    { ...plate, quantity: edited.quantity - sentQty, uniqueId: key, reservationLineKey: key, unsent: true },
  ];
};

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
      sentQty: item.qty,
      sentComment: item.comment || '',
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

/** Live stock for `itemCode`; `undefined` (no limit) without a profile or on a failed lookup. */
const fetchStock = async (
  posProfile: PosProfileCombined | null,
  itemCode: string,
): Promise<ItemAvailability | undefined> => {
  if (!posProfile?.branch || !posProfile?.company) return undefined;
  return getItemAvailability(
    { item_code: itemCode, branch: posProfile.branch, company: posProfile.company },
    { skipCache: true },
  ).catch(() => undefined);
};

/**
 * The single stock gate for every path that increases a cart quantity; `sync_order`
 * remains the authority. Call it in the same synchronous step as the cart update,
 * so quick repeated taps count each other.
 */
const fitsStock = (
  state: POSStore,
  availability: ItemAvailability | undefined,
  itemCode: string,
  quantity: number,
  replaceUniqueId?: string,
): boolean => {
  const { activeOrders, isUpdatingOrder, savedQtyByItem } = state;
  const savedQty = isUpdatingOrder ? savedQtyByItem[itemCode] || 0 : 0;
  const otherLines = activeOrders.filter((line) => line.uniqueId !== replaceUniqueId);
  const newTotal = cartQtyForItem(otherLines, itemCode) + quantity;
  const headroom = remainingHeadroom(availability, newTotal, savedQty);

  // Keeping or restoring what the order already holds is always allowed.
  if (newTotal <= savedQty || headroom === undefined || headroom > -1e-6) return true;

  showToast.error(t('cart.insufficient_capacity'));
  return false;
};

// Only the newest profile request may set the counter.
let profileRequest = 0;

const applyProfile = (
  profile: PosProfileCombined,
  set: (state: Partial<POSStore>) => void,
  get: () => POSStore,
) => {
  const previous = get().posProfile?.name;
  sessionStorage.setItem('posProfile', JSON.stringify(profile));
  set({
    posProfile: profile,
    profileLoading: false,
    currency: profile.currency || siteCurrencyCode() || 'INR'
  });
  get().applyAutoCustomer();
  if (previous && previous !== profile.name) get().fetchPaymentModes();
};

export const usePOSStore = create<POSStore>((set, get) => ({
  savedQtyByItem: {},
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
        if (profile && profile.country && 'custom_invoice_warning_time' in profile && !profileLacksDefaultCustomerConfig(profile) && profile.enable_payment_without_printing !== undefined) {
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
      const request = ++profileRequest;
      const combinedProfile = await getCombinedPosProfile();
      if (request !== profileRequest) return;
      applyProfile(combinedProfile, set, get);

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

  selectCounter: async (counter: string) => {
    // Counted even when nothing changes, so a slower earlier read cannot undo this choice.
    const request = ++profileRequest;
    if (get().posProfile?.name === counter) return;
    const profile = await getCombinedPosProfile(counter);
    if (request === profileRequest) applyProfile(profile, set, get);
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

  fetchMenuItems: async () => {
    const { posProfile, selectedOrderType, isUpdatingOrder, originalOrderType } = get();
    // An edited invoice whose type changed is priced from the new order type's menu, not the table's room menu.
    const leftDineIn = isUpdatingOrder && selectedOrderType !== 'Dine In' && selectedOrderType !== originalOrderType;
    const selectedRoom = leftDineIn ? null : get().selectedRoom;
    if (!posProfile?.branch) return;

    try {
      set({ menuLoading: true, error: null });
      const items = await getRestaurantMenu(posProfile.name, selectedRoom, selectedOrderType);
      
      const menuItems: MenuItem[] = items.map((item: any) => ({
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
      }));

      set({ menuItems });
    } catch (error) {
      set({ error: 'Failed to load menu items' });
      console.error('Error loading menu items:', error);
    } finally {
      set({ menuLoading: false });
    }
  },

  fetchAggregatorMenu: async (aggregator: string) => {
    try {
      set({ menuLoading: true, error: null });
      const items = await getAggregatorMenu(aggregator);
      
      const menuItems: MenuItem[] = items.map((item: any) => ({
        ...item,
        id: item.item,
        name: item.item_name,
        image: item.item_image || null,
        price: typeof item.rate === 'string' ? parseFloat(item.rate) : item.rate || 0,
        category: item.course
      }));

      set({ menuItems, menuLoading: false });
    } catch (error) {
      set({ error: 'Failed to load aggregator menu', menuLoading: false });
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
      const counter = get().posProfile?.name;
      const modes = await getPaymentModes(counter);
      // The counter was switched while its modes were loading.
      if (counter && counter !== get().posProfile?.name) return;
      set({ paymentModes: modes });
    } catch (error) {
      console.error('Failed to fetch payment modes:', error);
    }
  },

  initializeCart: async () => {
    set({ cartId: uuidv4() });
  },

  addToOrder: async (item: OrderItem, replaceUniqueId?: string) => {
    try {
      if (!get().validateQuantity(item.quantity)) {
        throw new CartError(`Quantity must be between ${MIN_QUANTITY} and ${MAX_QUANTITY}`);
      }

      const { orderId, selectedTable, selectedOrderType } = get();
      const availability = await fetchStock(get().posProfile, item.item);

      // The cashier may have moved to another order during the stock lookup.
      const current = get();
      if (
        current.orderId !== orderId ||
        current.selectedTable !== selectedTable ||
        current.selectedOrderType !== selectedOrderType
      ) {
        return false;
      }
      if (!fitsStock(current, availability, item.item, item.quantity, replaceUniqueId)) return false;

      // An edited line keeps its id: another line may already hold the same dish.
      const replaced = current.activeOrders.find((line) => line.uniqueId === replaceUniqueId);
      const uniqueId = replaced?.item === item.item ? replaced.uniqueId : generateUniqueId(item);
      const split = replaced && splitNotedPlates(replaced, { ...item, uniqueId });
      if (split) {
        set({
          activeOrders: current.activeOrders.flatMap((line) => (line === replaced ? split : [line])),
        });
        return true;
      }

      const cartLines = current.activeOrders.filter((line) => line.uniqueId !== replaceUniqueId);
      const existingItemIndex = cartLines.findIndex(orderItem => orderItem.uniqueId === uniqueId);

      if (existingItemIndex !== -1) {
        const existingItem = cartLines[existingItemIndex];
        const newQuantity = existingItem.quantity + item.quantity;
        const newComment = item.comment !== undefined ? item.comment : existingItem?.comment || "";

        if (!get().validateQuantity(newQuantity)) {
          throw new CartError(`Cannot add item. Total quantity would exceed ${MAX_QUANTITY}`);
        }

        const newOrders = [...cartLines];
        newOrders[existingItemIndex] = {
          ...existingItem,
          quantity: newQuantity,
          comment: newComment
        };
        
        set({ activeOrders: newOrders });
      } else {
        const newOrders = [
          ...cartLines,
          // A brand-new cart line owns its identity from creation: the
          // server persists this key on the invoice row and we echo it back
          // on every later sync (see OrderItem.reservationLineKey).
          { ...item, uniqueId, reservationLineKey: item.reservationLineKey || uniqueId },
        ];
        set({ activeOrders: newOrders });
      }
      return true;
    } catch (error) {
      if (error instanceof CartError) {
        set({ error: error.message });
      } else {
        set({ error: 'Failed to add item to cart' });
      }
      return false;
    }
  },

  loadOrderItems: (rows: POSInvoiceItem[]) => {
    const lines = invoiceRowsToCartItems(rows);
    set({ activeOrders: lines, savedQtyByItem: cartQtyByItem(lines) });
  },

  removeFromOrder: async (uniqueId: string) => {
    try {
      const newOrders = get().activeOrders.filter(item => item.uniqueId !== uniqueId);
      set({ activeOrders: newOrders });
    } catch (error) {
      set({ error: 'Failed to remove item from cart' });
    }
  },

  updateQuantity: async (uniqueId: string, quantity: number) => {
    try {
      if (!get().validateQuantity(quantity)) {
        throw new CartError(`Quantity must be between ${MIN_QUANTITY} and ${MAX_QUANTITY}`);
      }

      const line = get().activeOrders.find(item => item.uniqueId === uniqueId);
      if (line && quantity > line.quantity) {
        const availability = await fetchStock(get().posProfile, line.item);
        if (!fitsStock(get(), availability, line.item, quantity, uniqueId)) return;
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
    const newOrders = get().activeOrders.flatMap(item => {
      if (item.uniqueId !== uniqueId) return [item];
      const edited = { ...item, comment };
      return splitNotedPlates(item, edited) ?? [edited];
    });
    set({ activeOrders: newOrders });
  },

  clearOrder: async () => {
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

    set({ 
      activeOrders: [],
      selectedOrderType: type,
      isUpdatingOrder: false,
      orderId: null,
      searchQuery: '',
      ...(followDefault ? { selectedCustomer: resolveDefaultCustomer(type, posProfile) } : {}),
    });
    
    if (type !== 'Aggregators') {
      fetchMenuItems();
    }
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
    const uniqueId = generateUniqueId(item as OrderItem);
    const cartItem = get().activeOrders.find(orderItem => orderItem.uniqueId === uniqueId);
    return cartItem?.quantity || 0;
  },

  loadTableOrder: async (table: string) => {
    try {
      set({ orderLoading: true, error: null });
      const response = await getTableOrder(table);
      if (response.error) {
        showToast.error(response.error);
        get().setSelectedTable(null, null);
        return;
      }
      const order = response.message;
      if (order && order.name && order.items && order.items.length > 0) {
        const lines = invoiceRowsToCartItems(order.items);
        set({
          tableOrder: response,
          activeOrders: lines,
          savedQtyByItem: cartQtyByItem(lines),
          selectedCustomer: order.customer ? {
            id: order.customer,
            name: order.customer_name,
            phone: order.mobile_number,
          } : null,
          customerSource: 'order',
          isUpdatingOrder: true,
          orderId: order.name,
          noOfPax: order.no_of_pax || 1,
          lastModifiedTime: order.modified || null,
          orderComment: order.custom_comments || '',
        });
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
        set({
          tableOrder: order ? response : null,
          activeOrders: [],
          ...(orderCustomer
            ? { selectedCustomer: orderCustomer, customerSource: 'order' as CustomerSource }
            : {
                selectedCustomer: resolveDefaultCustomer(state.selectedOrderType, state.posProfile),
                customerSource: 'auto' as CustomerSource,
              }),
          isUpdatingOrder: false,
          orderId: order?.name || null,
          noOfPax: order?.no_of_pax || 1,
          lastModifiedTime: order?.modified || null,
          orderComment: order?.custom_comments || '',
        });
      }
    } catch (error) {
      set({
        error: 'Failed to load table order',
        tableOrder: null,
        activeOrders: [],
        selectedCustomer: null,
        customerSource: 'auto',
        isUpdatingOrder: false,
        orderId: null,
        noOfPax: 1,
        lastModifiedTime: null,
        orderComment: '',
      });
    } finally {
      set({ orderLoading: false });
    }
  },

  clearTableOrder: () => {
    const { selectedOrderType, posProfile } = get();
    set({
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
    });
  },

  setOrderForUpdate: (orderId: string | null, modified: string | null = null) => {
    set({ 
      isUpdatingOrder: orderId !== null,
      orderId,
      // Sent back on save so the server can refuse an edit of an outdated copy.
      lastModifiedTime: orderId !== null ? modified : null,
      originalOrderType: orderId !== null ? get().selectedOrderType : null,
    });
  },

  resetOrderState: () => {
    const { fetchMenuItems, posProfile } = get();
    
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