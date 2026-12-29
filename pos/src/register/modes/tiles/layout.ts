import type { LayoutTile, TileColor, TileLayout, TileSize } from '../../../lib/register-api';

/** Matches MAX_TILES of `save_pos_tile_layout`. */
export const MAX_TILES = 200;
export const ACTION_TILES = ['special', 'new'] as const;
export const SIZES: TileSize[] = ['1x1', '2x1', '2x2'];

export const COLOR_CLASSES: Record<TileColor, string> = {
  slate: 'bg-slate-100 border-slate-300',
  red: 'bg-red-100 border-red-300',
  orange: 'bg-orange-100 border-orange-300',
  amber: 'bg-amber-100 border-amber-300',
  green: 'bg-green-100 border-green-300',
  teal: 'bg-teal-100 border-teal-300',
  blue: 'bg-blue-100 border-blue-300',
  violet: 'bg-violet-100 border-violet-300',
  pink: 'bg-pink-100 border-pink-300',
};
export const COLORS = Object.keys(COLOR_CLASSES) as TileColor[];

export const SIZE_CLASSES: Record<TileSize, string> = {
  '1x1': '',
  '2x1': 'col-span-2',
  '2x2': 'col-span-2 row-span-2',
};

export const tileKey = (tile: Pick<LayoutTile, 'type' | 'id'>) => `${tile.type}:${tile.id}`;

/** Used until a layout is saved: every course, then every item. */
export const defaultTiles = (
  courses: Array<{ name: string }>,
  items: Array<{ item: string }>,
): LayoutTile[] => [
  ...courses.map((course): LayoutTile => ({ type: 'course', id: course.name, size: '1x1' })),
  ...items.map((entry): LayoutTile => ({ type: 'item', id: entry.item, size: '1x1' })),
];

export const moveTile = (tiles: LayoutTile[], from: number, to: number): LayoutTile[] => {
  if (from === to || from < 0 || to < 0 || from >= tiles.length || to >= tiles.length) return tiles;
  const next = [...tiles];
  const [moved] = next.splice(from, 1);
  next.splice(to, 0, moved);
  return next;
};

/** Course tiles set the order of the course tabs; courses without a tile keep their place after them. */
export const buildLayout = (tiles: LayoutTile[], previousOrder: string[]): TileLayout => {
  const placed = tiles.filter((tile) => tile.type === 'course').map((tile) => tile.id);
  return {
    version: 1,
    tiles,
    courseOrder: [...placed, ...previousOrder.filter((name) => !placed.includes(name))],
  };
};
