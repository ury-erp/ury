import { ArrowLeft, Star } from 'lucide-react';
import { formatCurrency } from '@ury/core';
import { Button, Input, Spinner, cn } from '@ury/ui';
import ProductDialog from '../../../components/ProductDialog';
import { t } from '../../../i18n';
import { cartQtyForItem } from '../../../lib/cart-capacity';
import { usePOSStore } from '../../../store/pos-store';
import { SELECTED_KEY } from '../../engine/selected';
import { useItemTap } from '../../engine/useItemTap';
import type { UseMenu } from '../../engine/useMenu';

export function FloorMenu({ menu, onBack }: { menu: UseMenu; onBack: () => void }) {
  const tap = useItemTap(menu);
  const cart = usePOSStore(s => s.activeOrders);
  const needsAggregator = usePOSStore(s => s.selectedOrderType === 'Aggregators' && !s.selectedAggregator);
  const paying = usePOSStore(s => s.isPaying);
  const special = menu.filter !== 'all';

  const body = () => {
    if (menu.loading) return <Spinner message={t('common.loading_menu_items')} />;
    if (needsAggregator) return <p className="p-4 text-center text-gray-600">{t('bill_header.aggregator')}</p>;
    if (menu.error && menu.allItems.length === 0) {
      return (
        <div role="alert" className="flex flex-col items-center gap-3 p-4 text-red-700">
          <p>{t('common.error_loading_menu_items')}</p>
          <Button variant="outline" className="h-11" onClick={() => usePOSStore.getState().fetchMenuItems()}>
            {t('common.retry')}
          </Button>
        </div>
      );
    }
    if (menu.items.length === 0) return <p className="p-4 text-center text-gray-600">{t('common.no_items_found')}</p>;
    return (
      <div className="grid grid-cols-[repeat(auto-fill,minmax(9rem,1fr))] gap-2">
        {menu.items.map(item => {
          const unavailable = menu.isUnavailable(item);
          const inCart = cartQtyForItem(cart, item.item);
          return (
            // aria-disabled, not disabled: a tap still explains why it is unavailable.
            <button
              type="button"
              key={item.id}
              aria-disabled={unavailable || undefined}
              {...tap.bind(item)}
              className={cn(
                'relative flex min-h-24 select-none flex-col justify-between gap-1 rounded-lg border border-border bg-white p-2 text-start',
                'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-600',
                unavailable && 'opacity-50',
              )}
            >
              {menu.showImage && item.image && (
                <img src={item.image} alt="" draggable={false} className="h-20 w-full rounded object-cover" />
              )}
              <span className="text-sm font-medium text-gray-900">{item.name}</span>
              {unavailable && <span className="text-xs text-red-700">{menu.unavailableReason(item)}</span>}
              <span className="text-sm font-semibold tabular-nums">{formatCurrency(item.price)}</span>
              {inCart > 0 && (
                <span className="absolute end-1 top-1 rounded-full bg-primary-600 px-2 text-xs font-semibold text-white">
                  {inCart}
                </span>
              )}
            </button>
          );
        })}
      </div>
    );
  };

  const chip = (selected: boolean) =>
    cn('h-11 shrink-0', selected && SELECTED_KEY);

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-2 p-3">
      <div className="flex gap-2">
        <Button variant="outline" className="h-11 gap-2" disabled={paying} onClick={onBack}>
          <ArrowLeft className="h-4 w-4 rtl:rotate-180" />
          {t('floor.back_to_tables')}
        </Button>
        <Input
          type="search"
          className="h-11 min-w-0 flex-1"
          aria-label={t('menu.search_placeholder')}
          placeholder={t('menu.search_placeholder')}
          value={menu.search}
          onChange={event => menu.setSearch(event.target.value)}
        />
        <Button
          variant="outline"
          className={cn(chip(special), 'gap-2')}
          aria-pressed={special}
          onClick={() => menu.setFilter(special ? 'all' : 'special')}
        >
          <Star className="h-4 w-4" />
          {t('menu.special_items')}
        </Button>
      </div>
      <div className="flex shrink-0 gap-2 overflow-x-auto p-0.5">
        <Button variant="outline" className={chip(!menu.course)} aria-pressed={!menu.course} onClick={() => menu.setCourse('')}>
          {t('pos_sidebar.all_items')}
        </Button>
        {menu.courses.map(course => (
          <Button
            key={course.name}
            variant="outline"
            className={chip(menu.course === course.name)}
            aria-pressed={menu.course === course.name}
            onClick={() => menu.setCourse(course.name)}
          >
            {course.label}
          </Button>
        ))}
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto">{body()}</div>
      {tap.isDialogOpen && <ProductDialog onClose={tap.closeDialog} />}
    </div>
  );
}
