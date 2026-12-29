import { useCallback, useEffect, useMemo, useRef } from 'react';
import { usePOSStore, type Category, type MenuItem } from '../../store/pos-store';
import { sortMenuItemsByAvailability, useMenuAvailability } from '../../lib/use-menu-availability';
import { getAvailabilityMessage, type ItemAvailability } from '../../lib/availability-api';
import { cartQtyForItem, remainingHeadroom } from '../../lib/cart-capacity';
import type { TileLayout } from '../../lib/register-api';

export const MENU_REFETCH_MS = 5 * 60 * 1000;
const REFRESH_BATCH = 8;

export interface MenuCourseEntry extends Category {
  count: number;
}

/** The profile's saved tile layout, or null when there is none or it cannot be read. */
export const parseTileLayout = (raw: unknown): TileLayout | null => {
  if (!raw) return null;
  try {
    const layout = typeof raw === 'string' ? JSON.parse(raw) : raw;
    return Array.isArray(layout?.tiles) ? (layout as TileLayout) : null;
  } catch {
    return null;
  }
};

/** Courses named in `order` come first, in that order; the rest keep their own. */
export const orderCourses = <T extends { name: string }>(courses: T[], order: string[] = []): T[] => {
  const rank = (name: string) => {
    const index = order.indexOf(name);
    return index === -1 ? order.length : index;
  };
  return [...courses].sort((a, b) => rank(a.name) - rank(b.name));
};

/** Exact item code first, else the only item whose code starts with `code`. */
export const findItemByCode = <T extends { item: string }>(items: T[], code: string): T | null => {
  const term = code.trim().toLowerCase();
  if (!term) return null;
  const exact = items.find((entry) => entry.item.toLowerCase() === term);
  if (exact) return exact;
  const matches = items.filter((entry) => entry.item.toLowerCase().startsWith(term));
  return matches.length === 1 ? matches[0] : null;
};

const loadMenu = async () => {
  const state = usePOSStore.getState();
  if (state.selectedOrderType !== 'Aggregators') {
    await state.fetchMenuItems();
  } else if (state.selectedAggregator?.customer) {
    await state.fetchAggregatorMenu(state.selectedAggregator.customer);
  }
};

/** Menu state for a register screen. Call it once per screen: it owns the availability checks and the refetch timer. */
export function useMenu() {
  const menuItems = usePOSStore((s) => s.menuItems);
  const categories = usePOSStore((s) => s.categories);
  const activeOrders = usePOSStore((s) => s.activeOrders);
  const posProfile = usePOSStore((s) => s.posProfile);
  const course = usePOSStore((s) => s.selectedCategory);
  const setCourse = usePOSStore((s) => s.setSelectedCategory);
  const search = usePOSStore((s) => s.searchQuery);
  const setSearch = usePOSStore((s) => s.setSearchQuery);
  const filter = usePOSStore((s) => s.quickFilter);
  const setFilter = usePOSStore((s) => s.setQuickFilter);
  const loading = usePOSStore((s) => s.menuLoading);
  const error = usePOSStore((s) => s.error);
  const disabled = usePOSStore((s) => s.menuLoading || s.profileLoading || s.orderLoading);

  const { availabilityMap, refetchItem } = useMenuAvailability(
    menuItems,
    posProfile?.branch,
    posProfile?.company
  );

  const latest = useRef({ menuItems, refetchItem });
  latest.current = { menuItems, refetchItem };

  useEffect(() => {
    loadMenu();
  }, [posProfile?.name]);

  const refresh = useCallback(async () => {
    const state = usePOSStore.getState();
    // Loading a menu clears the store's error, so leave a shown one alone.
    if (state.menuLoading || state.orderLoading || state.error) return;
    await loadMenu();
    // A failed background refetch keeps the menu on screen instead of replacing it with an error.
    if (usePOSStore.getState().error?.startsWith('Failed to load')) usePOSStore.setState({ error: null });

    const codes = Array.from(new Set(latest.current.menuItems.map((entry) => entry.item)));
    for (let i = 0; i < codes.length; i += REFRESH_BATCH) {
      await Promise.all(codes.slice(i, i + REFRESH_BATCH).map(latest.current.refetchItem));
    }
  }, []);

  useEffect(() => {
    const timer = setInterval(refresh, MENU_REFETCH_MS);
    return () => clearInterval(timer);
  }, [refresh]);

  const layout = useMemo(
    () =>
      parseTileLayout(
        (posProfile as { custom_pos_tile_layout?: unknown } | null)?.custom_pos_tile_layout
      ),
    [posProfile]
  );

  const courses = useMemo<MenuCourseEntry[]>(() => {
    const byName = new Map<string, MenuCourseEntry>(
      categories.map((entry) => [entry.name, { ...entry, count: 0 }])
    );
    menuItems.forEach((entry) => {
      if (!entry.course) return;
      const found = byName.get(entry.course);
      if (found) found.count += 1;
      // The cached course list can be older than the menu.
      else byName.set(entry.course, { name: entry.course, label: entry.course_label || entry.course, count: 1 });
    });
    return orderCourses([...byName.values()], layout?.courseOrder);
  }, [categories, menuItems, layout]);

  const items = useMemo(() => {
    const term = search.toLowerCase();
    const filtered = menuItems.filter(
      (entry) =>
        (!course || entry.course === course) &&
        (!term || entry.name.toLowerCase().includes(term) || entry.item.toLowerCase().includes(term)) &&
        (filter === 'all' || entry.special_dish === 1)
    );
    return sortMenuItemsByAvailability(filtered, availabilityMap);
  }, [menuItems, course, search, filter, availabilityMap]);

  const findByCode = useCallback((code: string) => findItemByCode(menuItems, code), [menuItems]);

  const availabilityOf = (item: Pick<MenuItem, 'item'>): ItemAvailability | undefined =>
    availabilityMap[item.item];

  /** Not sellable or none left. Unknown availability does not block. */
  const isUnavailable = (item: Pick<MenuItem, 'item'>): boolean => {
    const availability = availabilityOf(item);
    return (
      !!availability &&
      (!availability.sellable || (availability.available_qty != null && availability.available_qty <= 0))
    );
  };

  const unavailableReason = (item: Pick<MenuItem, 'item'>): string | null =>
    isUnavailable(item) ? getAvailabilityMessage(availabilityOf(item)?.reason_code) : null;

  /** Units that can still be added; undefined when there is no limit. */
  const headroom = (item: Pick<MenuItem, 'item'>): number | undefined =>
    remainingHeadroom(availabilityOf(item), cartQtyForItem(activeOrders, item.item));

  return {
    items,
    allItems: menuItems,
    courses,
    layout,
    course,
    setCourse,
    search,
    setSearch,
    filter,
    setFilter,
    findByCode,
    availability: availabilityMap,
    isUnavailable,
    unavailableReason,
    headroom,
    showImage: Boolean(posProfile?.show_image),
    loading,
    error,
    disabled,
    refresh,
  };
}

export type UseMenu = ReturnType<typeof useMenu>;
