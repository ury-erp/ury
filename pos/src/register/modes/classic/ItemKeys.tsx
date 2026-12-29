import { Star } from 'lucide-react';
import { formatCurrency } from '@ury/core';
import { Button, Spinner, cn } from '@ury/ui';
import ProductDialog from '../../../components/ProductDialog';
import { t } from '../../../i18n';
import { usePOSStore } from '../../../store/pos-store';
import { useItemTap } from '../../engine/useItemTap';
import type { UseMenu } from '../../engine/useMenu';

const courseKey = (selected: boolean) => cn(
  'min-h-11 w-full shrink-0 rounded-md border-2 px-2 py-1 text-start text-sm font-semibold',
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
            <div className="grid grid-cols-[repeat(auto-fill,minmax(8rem,1fr))] gap-2">
              {menu.items.map(item => {
                const reason = menu.unavailableReason(item);
                const count = inCart(item.item);
                return (
                  <button
                    key={item.id}
                    type="button"
                    data-testid="item-key"
                    aria-disabled={menu.isUnavailable(item) || menu.disabled}
                    className={cn(
                      'relative flex min-h-20 select-none flex-col justify-between gap-1 rounded-md border-2 border-gray-300 bg-white p-2 text-start',
                      'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-gray-900 active:bg-amber-100',
                      count > 0 && 'border-gray-900',
                      reason && 'bg-gray-200 text-gray-500',
                    )}
                    {...tap.bind(item)}
                  >
                    {menu.showImage && item.image && (
                      <img src={item.image} alt="" className="h-16 w-full rounded object-cover" />
                    )}
                    <span className="text-sm font-semibold leading-tight">{item.name}</span>
                    <span className="text-sm tabular-nums">{formatCurrency(item.price)}</span>
                    {reason && <span className="text-xs font-medium text-red-700">{reason}</span>}
                    {count > 0 && (
                      <span className="absolute end-1 top-1 rounded bg-gray-900 px-1.5 text-xs font-bold text-white">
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
        className="flex w-32 shrink-0 flex-col gap-1 overflow-y-auto border-s border-border p-1 xl:w-40"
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
            className={courseKey(menu.course === course.name)}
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
