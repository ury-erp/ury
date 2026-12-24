//Not currently used, will update later
import { useState, useEffect, useRef } from 'react';
import { Search, Command, X } from 'lucide-react';
import { usePOSStore } from '../store/pos-store';
import { cn } from '@ury/ui';
import { formatCurrency } from '@ury/core';
import { Button, Input } from '@ury/ui';
import { Dialog, DialogContent } from '@ury/ui';
import { t } from '../i18n';

const Spotlight = () => {
  const [isOpen, setIsOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [selectedIndex, setSelectedIndex] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);
  const { menuItems, setSelectedItem, posProfile } = usePOSStore();

  const filteredItems = menuItems.filter(item =>
    item.name.toLowerCase().includes(query.toLowerCase()) ||
    item.category?.toLowerCase().includes(query.toLowerCase())
  ).slice(0, 10);

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key === 'k') {
        e.preventDefault();
        setIsOpen(true);
      }
      if (e.key === 'Escape') {
        setIsOpen(false);
      }
    };

    document.addEventListener('keydown', handleKeyDown);
    return () => document.removeEventListener('keydown', handleKeyDown);
  }, []);

  useEffect(() => {
    if (isOpen && inputRef.current) {
      inputRef.current.focus();
    }
  }, [isOpen]);

  const handleSelect = (item: typeof menuItems[0]) => {
    setSelectedItem(item);
    setIsOpen(false);
    setQuery('');
    setSelectedIndex(0);
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setSelectedIndex(prev => Math.min(prev + 1, filteredItems.length - 1));
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setSelectedIndex(prev => Math.max(prev - 1, 0));
    } else if (e.key === 'Enter' && filteredItems[selectedIndex]) {
      e.preventDefault();
      handleSelect(filteredItems[selectedIndex]);
    }
  };

  return (
    <Dialog open={isOpen} onOpenChange={setIsOpen}>
      <DialogContent className="bg-white rounded-lg shadow-xl w-full max-w-2xl p-0">
        <div className="flex items-center border-b border-border p-4">
          <Search className="w-5 h-5 text-gray-400 me-3" />
          <Input
            ref={inputRef}
            type="text"
            placeholder={t('menu.search_placeholder')}
            className="flex-1 outline-none text-lg border-0 shadow-none focus:ring-0"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={handleKeyDown}
          />
          <Button
            onClick={() => setIsOpen(false)}
            variant="ghost"
            size="icon"
            className="ms-3"
          >
            <X className="w-5 h-5" />
          </Button>
        </div>

        <div className="max-h-96 overflow-y-auto">
          {filteredItems.length > 0 ? (
            filteredItems.map((item, index) => (
              <Button
                key={item.id}
                onClick={() => handleSelect(item)}
                variant="ghost"
                className={cn(
                  'w-full flex items-center p-4 hover:bg-gray-50 transition-colors',
                  index === selectedIndex && 'bg-blue-50'
                )}
              >
                {Boolean(posProfile?.show_image) && item.image && (
                  <img
                    src={item.image}
                    alt={item.name}
                    className="w-12 h-12 object-cover rounded me-4"
                  />
                )}
                <div className="flex-1 text-start">
                  <div className="font-medium">{item.name}</div>
                  <div className="text-sm text-gray-500">{item.category}</div>
                </div>
                <div className="text-end">
                  <div className="font-medium">{formatCurrency(item.price)}</div>
                </div>
              </Button>
            ))
          ) : (
            <div className="p-4 text-center text-gray-500">
              {t('common.no_items_found')}
            </div>
          )}
        </div>

        <div className="border-t border-border p-4 text-sm text-gray-500">
          <div className="flex items-center justify-between">
            <span>{t('spotlight.hint')}</span>
            <div className="flex items-center gap-2">
              <Command className="w-4 h-4" />
              <span>K</span>
            </div>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
};
export default Spotlight; 
