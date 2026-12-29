import { useState } from 'react';
import { LayoutGrid, Search, Star } from 'lucide-react';
import { Button, Input, Spinner, cn } from '@ury/ui';
import { formatCurrency } from '@ury/core';
import ProductDialog from '../../../components/ProductDialog';
import { t } from '../../../i18n';
import type { LayoutTile } from '../../../lib/register-api';
import { cartQtyForItem } from '../../../lib/cart-capacity';
import { usePOSStore, type MenuItem } from '../../../store/pos-store';
import { useRootStore } from '../../../store/root-store';
import { useRegisterActions } from '../../engine/components/RegisterActions';
import { useItemTap } from '../../engine/useItemTap';
import type { UseMenu } from '../../engine/useMenu';
import { LayoutEditor } from './LayoutEditor';
import { courseColor, defaultTiles, tileKey } from './layout';
import { Tile } from './Tile';

const EDIT_ROLES = ['URY Manager', 'URY Admin', 'System Manager'];

/** Search, course tabs and the tile grid. */
export function MenuPane({ menu, onAdded }: { menu: UseMenu; onAdded: () => void }) {
  const tap = useItemTap(menu);
  const { newOrder } = useRegisterActions();
  const cart = usePOSStore((s) => s.activeOrders);
  const needsAggregator = usePOSStore((s) => s.selectedOrderType === 'Aggregators' && !s.selectedAggregator?.customer);
  const user = useRootStore((s) => s.user);
  const [editing, setEditing] = useState(false);
  const canEdit = Boolean(user?.roles?.some((role) => EDIT_ROLES.includes(role)));

  const { course, search, filter } = menu;
  const home = !search && !course && filter === 'all';
  const byCode = new Map(menu.allItems.map((entry) => [entry.item, entry]));
  const courseByName = new Map(menu.courses.map((entry) => [entry.name, entry]));

  const tileLabel = (tile: Pick<LayoutTile, 'type' | 'id'>): string | null => {
    if (tile.type === 'item') return byCode.get(tile.id)?.name ?? null;
    if (tile.type === 'course') return courseByName.get(tile.id)?.label ?? null;
    if (tile.id === 'special') return t('menu.special_items');
    if (tile.id === 'new') return t('cart.new_order');
    return null;
  };

  const show = (nextCourse: string, nextFilter: 'all' | 'special' = 'all') => {
    menu.setSearch('');
    menu.setCourse(nextCourse);
    menu.setFilter(nextFilter);
  };

  const itemTile = (item: MenuItem, tile?: LayoutTile) => {
    const handlers = tap.bind(item);
    const reason = menu.unavailableReason(item);
    return (
      <Tile
        key={tile ? tileKey(tile) : item.id}
        label={item.name}
        detail={formatCurrency(item.price)}
        reason={reason}
        aria-disabled={reason ? true : undefined}
        count={cartQtyForItem(cart, item.item)}
        image={menu.showImage ? item.image : null}
        size={tile?.size}
        color={tile?.color}
        {...handlers}
        onClick={() => {
          const before = usePOSStore.getState().activeOrders;
          handlers.onClick();
          if (usePOSStore.getState().activeOrders !== before) onAdded();
        }}
      />
    );
  };

  const layoutTile = (tile: LayoutTile) => {
    if (tile.type === 'item') {
      const item = byCode.get(tile.id);
      return item ? itemTile(item, tile) : null;
    }
    const label = tileLabel(tile);
    if (label === null) return null;
    const entry = tile.type === 'course' ? courseByName.get(tile.id) : undefined;
    const open = () => {
      if (tile.type === 'course') show(tile.id);
      else if (tile.id === 'special') show('', 'special');
      else newOrder();
    };
    return (
      <Tile
        key={tileKey(tile)}
        label={label}
        detail={entry ? t('register_tiles.item_count', { count: entry.count }) : undefined}
        size={tile.size}
        color={tile.color ?? (tile.type === 'course' ? courseColor(menu.courses, tile.id) : 'blue')}
        initial={tile.type === 'course'}
        onClick={open}
      />
    );
  };

  // A saved layout with nothing on this menu (an aggregator's, say) would leave home blank.
  const saved = menu.layout?.tiles ?? [];
  const useSaved = saved.length > 0 && (
    saved.every((tile) => tile.type === 'action')
    || saved.some((tile) => tile.type !== 'action' && tileLabel(tile) !== null)
  );

  const soldOut = (tile: LayoutTile) => {
    const item = tile.type === 'item' ? byCode.get(tile.id) : undefined;
    return Boolean(item && menu.isUnavailable(item));
  };

  const homeTiles = () => {
    const all = useSaved ? saved : defaultTiles(menu.items);
    // Sold-out items go last so nothing sellable sits behind them.
    return [...all.filter((tile) => !soldOut(tile)), ...all.filter(soldOut)].map(layoutTile);
  };

  const tiles = home ? homeTiles() : menu.items.map((item) => itemTile(item));

  const tab = (key: string, label: string, active: boolean, onClick: () => void) => (
    <Button
      key={key}
      variant="outline"
      aria-pressed={active}
      className={cn('h-11 shrink-0', active && 'border-primary-600 bg-primary-50 text-primary-700')}
      onClick={onClick}
    >
      {label}
    </Button>
  );

  const body = () => {
    if (menu.loading && menu.allItems.length === 0) {
      return <div className="flex flex-1 items-center justify-center"><Spinner message={t('common.loading_menu_items')} /></div>;
    }
    if (needsAggregator) {
      return <p className="p-6 text-center text-gray-600">{t('register_tiles.pick_aggregator')}</p>;
    }
    if (menu.error && menu.allItems.length === 0) {
      return (
        <div role="alert" className="flex flex-1 flex-col items-center justify-center gap-3 text-center">
          <p className="font-medium text-red-700">{t('common.error_loading_menu_items')}</p>
          <p className="text-sm text-gray-500">{menu.error}</p>
          <Button className="h-11" onClick={() => void usePOSStore.getState().fetchMenuItems()}>{t('common.retry')}</Button>
        </div>
      );
    }
    if (menu.items.length === 0 && !(home && useSaved)) {
      return <p className="p-6 text-center text-gray-600">{t('common.no_items_found')}</p>;
    }
    return (
      <div
        data-testid="tile-grid"
        className={cn(
          'grid min-h-0 flex-1 grid-cols-[repeat(auto-fill,minmax(8rem,1fr))] content-start gap-2 overflow-y-auto p-1',
          menu.showImage ? 'auto-rows-[8rem]' : 'auto-rows-[6rem]',
        )}
      >
        {tiles}
      </div>
    );
  };

  if (editing) {
    return <LayoutEditor menu={menu} tileLabel={tileLabel} onDone={() => setEditing(false)} />;
  }

  return (
    <>
      <div className="flex gap-2">
        <div className="relative min-w-0 flex-1">
          <Search className="pointer-events-none absolute start-3 top-1/2 h-4 w-4 -translate-y-1/2 text-gray-400" />
          <Input
            type="search"
            className="h-11 ps-9"
            aria-label={t('menu.search_placeholder')}
            placeholder={t('menu.search_placeholder')}
            value={search}
            onChange={(event) => menu.setSearch(event.target.value)}
          />
        </div>
        {canEdit && (
          <Button
            variant="outline"
            className="h-11 gap-2"
            disabled={menu.allItems.length === 0}
            onClick={() => {
              show('');
              setEditing(true);
            }}
          >
            <LayoutGrid className="h-4 w-4" />
            {t('register_tiles.edit_layout')}
          </Button>
        )}
      </div>

      <div className="flex shrink-0 gap-2 overflow-x-auto p-1" role="group" aria-label={t('register_tiles.courses')}>
        {tab('home', t('common.all'), home, () => show(''))}
        <Button
          variant="outline"
          aria-pressed={filter === 'special'}
          className={cn('h-11 shrink-0 gap-2', filter === 'special' && 'border-primary-600 bg-primary-50 text-primary-700')}
          onClick={() => show('', filter === 'special' ? 'all' : 'special')}
        >
          <Star className="h-4 w-4" />
          {t('menu.special_items')}
        </Button>
        {menu.courses.map((entry) => tab(`course:${entry.name}`, entry.label, course === entry.name, () => show(entry.name)))}
      </div>

      {body()}

      {tap.isDialogOpen && <ProductDialog onClose={tap.closeDialog} />}
    </>
  );
}
