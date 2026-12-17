import { useEffect, useMemo } from 'react';
import { usePOSStore } from '../store/pos-store';
import MenuCard from './MenuCard';
import { Spinner } from '@ury/ui';
import { cn } from '@ury/ui';
import { t } from '../i18n';
import { useMenuAvailability, sortMenuItemsByAvailability } from '../lib/use-menu-availability';

interface MenuListProps {
  onItemClick: (item: any) => void;
}

const MenuList: React.FC<MenuListProps> = ({ onItemClick }) => {
  const {
    menuItems,
    menuLoading,
    error,
    selectedCategory,
    searchQuery,
    quickFilter,
    fetchMenuItems,
    isMenuInteractionDisabled,
    isOrderInteractionDisabled,
    posProfile
  } = usePOSStore();

  useEffect(() => {
    fetchMenuItems();
  }, [fetchMenuItems]);

  const { availabilityMap } = useMenuAvailability(
    menuItems,
    posProfile?.branch,
    posProfile?.company
  );

  const filteredItems = useMemo(() => {
    const filtered = menuItems.filter(item => {
      const searchTerm = searchQuery.toLowerCase();
      const matchesCategory = !selectedCategory || item.course === selectedCategory;
      const matchesSearch = !searchQuery || 
        item.name.toLowerCase().includes(searchTerm) ||
        item.item.toLowerCase().includes(searchTerm);
      const matchesFilter = quickFilter === 'all' || 
        (quickFilter === 'special' && item.special_dish === 1);
      
      return matchesCategory && matchesSearch && matchesFilter;
    });

    return sortMenuItemsByAvailability(filtered, availabilityMap);
  }, [menuItems, selectedCategory, searchQuery, quickFilter, availabilityMap]);

  const isInteractionDisabled = isMenuInteractionDisabled() || isOrderInteractionDisabled();

  return (
    <div className="flex-1 overflow-auto bg-gray-50 [&::-webkit-scrollbar]:hidden [-ms-overflow-style:none] [scrollbar-width:none]">
      <div className="max-w-screen-xl mx-auto p-4 pb-40">
        {menuLoading ? (
          <div className="h-96">
            <Spinner message={t('common.loading_menu_items')} />
          </div>
        ) : error ? (
          <div className="flex items-center justify-center h-96">
            <div className="text-red-600 text-center">
              <p className="text-lg font-medium">{t('common.error_loading_menu_items')}</p>
              <p className="text-sm mt-2">{error}</p>
            </div>
          </div>
        ) : filteredItems.length === 0 ? (
          <div className="flex items-center justify-center h-96">
            <div className="text-gray-500 text-center">
              <p className="text-lg font-medium">{t('common.no_items_found')}</p>
              <p className="text-sm mt-2">{t('common.try_adjusting_filters')}</p>
            </div>
          </div>
        ) : (
          <div className={cn(
            "grid grid-cols-2 md:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5 gap-3",
            isInteractionDisabled && "opacity-50 pointer-events-none"
          )}>
            {filteredItems.map((item) => (
              <MenuCard
                key={item.id}
                id={item.id}
                name={item.name}
                price={item.price}
                item_image={item.image}
                course={item.course_label || item.course}
                item={item.item}
                onClick={() => onItemClick(item)}
                disabled={isInteractionDisabled}
                branch={posProfile?.branch}
                company={posProfile?.company}
                availability={availabilityMap[item.item]}
                showImage={Boolean(posProfile?.show_image)}
              />
            ))}
          </div>
        )}
      </div>
    </div>
  );
};

export default MenuList; 