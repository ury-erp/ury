import { Star } from 'lucide-react';
import { formatCurrency } from '@ury/core';
import { Button, Spinner, cn } from '@ury/ui';
import ProductDialog from '../../../components/ProductDialog';
import { t } from '../../../i18n';
import { usePOSStore } from '../../../store/pos-store';
import { useItemTap } from '../../engine/useItemTap';
import type { UseMenu } from '../../engine/useMenu';
import { courseStripe } from './courses';

const courseKey = (selected: boolean) => cn(
  'min-h-11 w-full shrink-0 rounded-md border-2 border-s-8 px-2 py-1 text-start text-sm font-semibold',
  'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-gray-900 focus-visible:ring-offset-1',
  selected ? 'border-gray-900 bg-gray-900 text-white' : 'border-gray-300 bg-white text-gray-900',
);

/** Item buttons, with the course column at the end. */
export function ItemKeys({ menu }: { menu: UseMenu }) {
  const tap = useItemTap(menu);
  const cart = usePOSStore(s => s.activeOrders);
  const inCart = (item: string) =>
    cart.filter(line => line.item === item).reduce((sum, line) => sum + line.quantity, 0);

  return (
    <>
      <section className="flex min-w-0 flex-1 flex-col" aria-label={t('pos_mode.classic.items')}>
        <p className="shrink-0 px-2 pt-1 text-xs text-gray-500">{t('pos_mode.classic.hold_hint')}</p>
        <div className="min-h-0 flex-1 overflow-y-auto p-2">
          {menu.loading ? (
            <Spinner message={t('common.loading_menu_items')} />
          ) : menu.error && menu.allItems.length === 0 ? (
            <div role="alert" className="flex flex-col items-center gap-2 p-4">
              <p className="text-sm text-red-700">{t('common.error_loading_menu_items')}</p>
              <Button variant="outline" className="h-11" onClick={() => void usePOSStore.getState().fetchMenuItems()}>
                {t('common.retry')}
              </Button>
            </div>
          ) : menu.items.length === 0 ? (
            <p className="p-4 text-center text-sm text-gray-500">{t('common.no_items_found')}</p>
          ) : (
            <div className="grid grid-cols-[repeat(auto-fill,minmax(7rem,1fr))] gap-1.5">
              {menu.items.map(item => {
                const reason = menu.unavailableReason(item);
                const count = inCart(item.item);
                // The key is small: the full reason stays in the tooltip.
                const shortReason = reason === t('menu.availability.sold_out')
                  ? reason
                  : reason === t('menu.availability.not_today')
                    ? t('pos_mode.classic.not_today')
                    : reason && t('menu.unavailable');
                return (
                  <button
                    key={item.id}
                    type="button"
                    data-testid="item-key"
                    aria-disabled={menu.isUnavailable(item) || menu.disabled}
                    title={reason ? `${item.name}: ${reason}` : item.name}
                    className={cn(
                      'relative flex h-16 select-none flex-col justify-between overflow-hidden rounded-md border-2 border-s-4 border-gray-300 bg-white px-1.5 py-1 text-start',
                      'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-gray-900 active:bg-amber-100',
                      count > 0 && 'border-gray-900',
                      courseStripe(menu.courses, item.course),
                      reason && 'bg-gray-200 text-gray-500',
                    )}
                    {...tap.bind(item)}
                  >
                    <span className={cn('line-clamp-2 text-xs font-semibold leading-tight', count > 0 && 'pe-5')}>
                      {item.name}
                    </span>
                    <span className="flex w-full items-center justify-between gap-1">
                      {reason
                        ? <span className="truncate text-xs font-medium text-red-700">{shortReason}</span>
                        : <span className="text-xs tabular-nums">{formatCurrency(item.price)}</span>}
                      {menu.showImage && item.image && !reason && (
                        <img src={item.image} alt="" className="h-5 w-5 shrink-0 rounded object-cover" />
                      )}
                    </span>
                    {count > 0 && (
                      <span className="absolute end-0.5 top-0.5 rounded bg-gray-900 px-1.5 text-xs font-bold text-white">
                        {count}
                      </span>
                    )}
                  </button>
                );
              })}
            </div>
          )}
        </div>
      </section>

      <nav
        aria-label={t('pos_mode.classic.courses')}
        className="flex w-32 shrink-0 flex-col gap-1 overflow-y-auto border-s border-border p-1 xl:w-36"
      >
        <button
          type="button"
          aria-pressed={menu.filter === 'special'}
          className={cn(courseKey(menu.filter === 'special'), 'flex items-center gap-1')}
          onClick={() => menu.setFilter(menu.filter === 'special' ? 'all' : 'special')}
        >
          <Star className="h-4 w-4 shrink-0" />
          {t('menu.special_items')}
        </button>
        <button type="button" aria-pressed={!menu.course} className={courseKey(!menu.course)} onClick={() => menu.setCourse('')}>
          {t('common.all')}
        </button>
        {menu.courses.map(course => (
          <button
            key={course.name}
            type="button"
            aria-pressed={menu.course === course.name}
            className={cn(courseKey(menu.course === course.name), courseStripe(menu.courses, course.name))}
            onClick={() => menu.setCourse(course.name)}
          >
            {course.label}
          </button>
        ))}
      </nav>

      {tap.isDialogOpen && <ProductDialog onClose={tap.closeDialog} />}
    </>
  );
}
