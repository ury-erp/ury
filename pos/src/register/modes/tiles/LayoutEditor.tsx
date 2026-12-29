import { useState } from 'react';
import { ArrowLeft, ArrowRight, Plus, Trash2 } from 'lucide-react';
import { Button, Dialog, DialogContent, DialogHeader, DialogTitle, Input, cn, showToast } from '@ury/ui';
import { t } from '../../../i18n';
import { saveTileLayout } from '../../../lib/register-api';
import type { LayoutTile, TileColor, TileLayout } from '../../../lib/register-api';
import { usePOSStore } from '../../../store/pos-store';
import type { UseMenu } from '../../engine/useMenu';
import { SELECTED_KEY } from '../../engine/selected';
import { ACTION_TILES, COLORS, COLOR_CLASSES, MAX_TILES, SIZES, buildLayout, courseColor, defaultTiles, moveTile, tileKey } from './layout';
import { Tile } from './Tile';

const SIZE_LABELS = { '1x1': 'register_tiles.small', '2x1': 'register_tiles.wide', '2x2': 'register_tiles.large' };

export interface LayoutEditorProps {
  menu: UseMenu;
  /** Name shown on a tile; null when it is not on the current menu. */
  tileLabel: (tile: Pick<LayoutTile, 'type' | 'id'>) => string | null;
  onDone: () => void;
}

export function LayoutEditor({ menu, tileLabel, onDone }: LayoutEditorProps) {
  const saved = menu.layout?.tiles.length ? menu.layout : null;
  const initial = () => defaultTiles(menu.allItems).slice(0, MAX_TILES);
  const [tiles, setTiles] = useState<LayoutTile[]>(() => saved?.tiles ?? initial());
  // An untouched default is saved as empty, so new menu items keep appearing.
  const [isDefault, setDefault] = useState(!saved);
  const [selected, setSelected] = useState<number | null>(null);
  const [dragged, setDragged] = useState<number | null>(null);
  const [adding, setAdding] = useState(false);
  const [query, setQuery] = useState('');
  const [saving, setSaving] = useState(false);

  const change = (next: LayoutTile[]) => {
    setTiles(next);
    setDefault(false);
  };

  const move = (from: number, to: number) => {
    const next = moveTile(tiles, from, to);
    if (next === tiles) return;
    change(next);
    setSelected(to);
  };

  const patch = (values: Partial<LayoutTile>) => {
    if (selected === null) return;
    change(tiles.map((tile, index) => (index === selected ? { ...tile, ...values } : tile)));
  };

  const setColor = (color: TileColor | undefined) => patch({ color });

  const reset = () => {
    setTiles(initial());
    setDefault(true);
    setSelected(null);
  };

  const save = async () => {
    const profile = usePOSStore.getState().posProfile;
    if (!profile) return;
    const layout: TileLayout = isDefault
      ? { version: 1, tiles: [], courseOrder: [] }
      : buildLayout(tiles, menu.layout?.courseOrder ?? []);
    setSaving(true);
    try {
      await saveTileLayout(profile.name, layout);
      await usePOSStore.getState().fetchPosProfile();
      showToast.success(t('register_tiles.saved'));
      onDone();
    } catch (error) {
      console.error('Failed to save the tile layout:', error);
      showToast.error(t('register_tiles.save_failed'));
      setSaving(false);
    }
  };

  const used = new Set(tiles.map(tileKey));
  const term = query.trim().toLowerCase();
  const candidates = [
    ...ACTION_TILES.map((id) => ({ type: 'action' as const, id })),
    ...menu.courses.map((course) => ({ type: 'course' as const, id: course.name })),
    ...menu.allItems.map((entry) => ({ type: 'item' as const, id: entry.item })),
  ].filter((tile) => !used.has(tileKey(tile)) && (tileLabel(tile) ?? tile.id).toLowerCase().includes(term));

  const current = selected === null ? null : tiles[selected];

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-2">
      <div className="flex flex-wrap items-center gap-2" role="toolbar" aria-label={t('register_tiles.edit_layout')}>
        <Button variant="outline" className="h-11 gap-2" disabled={tiles.length >= MAX_TILES} onClick={() => setAdding(true)}>
          <Plus className="h-4 w-4" />
          {t('register_tiles.add_tile')}
        </Button>
        <Button variant="outline" className="h-11" onClick={reset}>{t('register_tiles.reset')}</Button>
        <div className="ms-auto flex gap-2">
          <Button variant="outline" className="h-11" disabled={saving} onClick={onDone}>{t('common.cancel')}</Button>
          <Button className="h-11" disabled={saving} onClick={save}>{t('common.save')}</Button>
        </div>
      </div>

      {current ? (
        <div className="flex flex-wrap items-center gap-2">
          <Button variant="outline" size="icon" aria-label={t('register_tiles.move_earlier')} disabled={selected === 0} onClick={() => move(selected!, selected! - 1)}>
            <ArrowLeft className="h-4 w-4 rtl:rotate-180" />
          </Button>
          <Button variant="outline" size="icon" aria-label={t('register_tiles.move_later')} disabled={selected === tiles.length - 1} onClick={() => move(selected!, selected! + 1)}>
            <ArrowRight className="h-4 w-4 rtl:rotate-180" />
          </Button>
          {SIZES.map((size) => (
            <Button key={size} variant="outline" className={cn('h-11', current.size === size && SELECTED_KEY)} aria-pressed={current.size === size} onClick={() => patch({ size })}>
              {t(SIZE_LABELS[size])}
            </Button>
          ))}
          <div className="flex flex-wrap gap-1" role="group" aria-label={t('register_tiles.colour')}>
            {[undefined, ...COLORS].map((color) => (
              <button
                key={color ?? 'none'}
                type="button"
                aria-label={t(`register_tiles.colours.${color ?? 'none'}`)}
                aria-pressed={current.color === color}
                className={cn(
                  'h-11 w-11 rounded-md border focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                  color ? COLOR_CLASSES[color] : 'border-border bg-card',
                  current.color === color && 'ring-2 ring-primary-600',
                )}
                onClick={() => setColor(color)}
              />
            ))}
          </div>
          <Button
            variant="outline"
            className="h-11 gap-2 text-red-600"
            onClick={() => {
              change(tiles.filter((_, index) => index !== selected));
              setSelected(null);
            }}
          >
            <Trash2 className="h-4 w-4" />
            {t('register_tiles.remove')}
          </Button>
        </div>
      ) : (
        <p className="text-sm text-gray-600">{t('register_tiles.edit_hint')}</p>
      )}

      <div className="grid min-h-0 flex-1 auto-rows-[6rem] grid-cols-[repeat(auto-fill,minmax(8rem,1fr))] content-start gap-2 overflow-y-auto p-1">
        {tiles.map((tile, index) => (
          <Tile
            key={tileKey(tile)}
            label={tileLabel(tile) ?? tile.id}
            reason={tileLabel(tile) === null ? t('register_tiles.not_on_menu') : null}
            size={tile.size}
            color={tile.color ?? (tile.type === 'course' ? courseColor(menu.courses, tile.id) : undefined)}
            initial={tile.type === 'course'}
            selected={selected === index}
            aria-pressed={selected === index}
            draggable
            onClick={() => setSelected(index)}
            onDragStart={(event) => {
              setDragged(index);
              event.dataTransfer?.setData('text/plain', tileKey(tile));
            }}
            onDragOver={(event) => event.preventDefault()}
            onDrop={(event) => {
              event.preventDefault();
              if (dragged !== null) move(dragged, index);
              setDragged(null);
            }}
            onKeyDown={(event) => {
              const rtl = document.documentElement.dir === 'rtl';
              const step = event.key === 'ArrowRight' ? (rtl ? -1 : 1) : event.key === 'ArrowLeft' ? (rtl ? 1 : -1) : 0;
              if (!step) return;
              event.preventDefault();
              move(index, index + step);
            }}
          />
        ))}
      </div>

      {adding && (
        <Dialog open onOpenChange={setAdding}>
          <DialogContent onClose={() => setAdding(false)}>
            <DialogHeader>
              <DialogTitle>{t('register_tiles.add_tile')}</DialogTitle>
            </DialogHeader>
            <div className="flex flex-col gap-2 p-6 pt-0">
              <Input
                className="h-11"
                aria-label={t('menu.search_placeholder')}
                placeholder={t('menu.search_placeholder')}
                value={query}
                onChange={(event) => setQuery(event.target.value)}
              />
              <div className="flex max-h-80 flex-col gap-1 overflow-y-auto">
                {candidates.length === 0 && <p className="text-sm text-gray-500">{t('common.no_items_found')}</p>}
                {candidates.map((tile) => (
                  <Button
                    key={tileKey(tile)}
                    variant="outline"
                    className="h-auto min-h-11 justify-between gap-2 whitespace-normal text-start"
                    onClick={() => {
                      change([...tiles, { ...tile, size: '1x1' }]);
                      setSelected(tiles.length);
                      setAdding(false);
                      setQuery('');
                    }}
                  >
                    <span>{tileLabel(tile) ?? tile.id}</span>
                    <span className="text-xs text-gray-500">{t(`register_tiles.type_${tile.type}`)}</span>
                  </Button>
                ))}
              </div>
            </div>
          </DialogContent>
        </Dialog>
      )}
    </div>
  );
}
