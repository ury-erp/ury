import type { ButtonHTMLAttributes } from 'react';
import { cn } from '@ury/ui';
import type { TileColor, TileSize } from '../../../lib/register-api';
import { COLOR_CLASSES, SIZE_CLASSES } from './layout';

export interface TileProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  label: string;
  detail?: string;
  /** Why it cannot be added, shown on the tile. */
  reason?: string | null;
  count?: number;
  image?: string | null;
  size?: TileSize;
  color?: TileColor;
  selected?: boolean;
}

/** One square of the grid: a course, an item or an action. */
export function Tile({ label, detail, reason, count, image, size = '1x1', color, selected, className, ...props }: TileProps) {
  return (
    <button
      type="button"
      data-testid="tile"
      className={cn(
        'relative flex min-h-11 min-w-0 select-none touch-manipulation flex-col justify-end overflow-hidden rounded-lg border p-2 text-start shadow-sm',
        'hover:brightness-95 active:scale-[0.98] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1',
        color ? COLOR_CLASSES[color] : 'border-border bg-card',
        SIZE_CLASSES[size],
        selected && 'ring-2 ring-primary-600',
        reason && 'opacity-60',
        className,
      )}
      {...props}
    >
      {image && (
        <img src={image} alt="" draggable={false} className="mb-1 min-h-0 w-full flex-1 rounded object-cover" />
      )}
      <span className="line-clamp-2 text-sm font-medium leading-5 text-gray-900">{label}</span>
      {detail && <span className="text-xs tabular-nums text-gray-600">{detail}</span>}
      {reason && <span className="truncate text-xs font-medium text-red-700">{reason}</span>}
      {Boolean(count) && (
        <span className="absolute end-1 top-1 min-w-6 rounded-full bg-gray-900 px-1.5 text-center text-xs font-semibold leading-6 text-white">
          {count}
        </span>
      )}
    </button>
  );
}
