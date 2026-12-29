import type { ComponentType } from 'react';
import { Armchair, Keyboard, LayoutDashboard, LayoutGrid, ListTree, type LucideIcon } from 'lucide-react';

/** Matches the options of POS Profile `custom_pos_mode`. */
export type PosModeId = 'Standard' | 'Tiles' | 'Classic' | 'Keyboard' | 'Floor';

export interface PosMode {
  id: PosModeId;
  labelKey: string;
  descriptionKey: string;
  icon: LucideIcon;
  /** Absent for Standard: RegisterRoute renders today's POS page itself. */
  load?: () => Promise<{ default: ComponentType }>;
}

const mode = (id: PosModeId, icon: LucideIcon, load?: PosMode['load']): PosMode => ({
  id,
  icon,
  load,
  labelKey: `pos_mode.${id.toLowerCase()}.name`,
  descriptionKey: `pos_mode.${id.toLowerCase()}.description`,
});

export const POS_MODES: PosMode[] = [
  mode('Standard', LayoutDashboard),
  mode('Tiles', LayoutGrid, () => import('./tiles')),
  mode('Classic', ListTree, () => import('./classic')),
  mode('Keyboard', Keyboard, () => import('./keyboard')),
  mode('Floor', Armchair, () => import('./floor')),
];

export const isPosModeId = (value: unknown): value is PosModeId =>
  POS_MODES.some((m) => m.id === value);

/** Unknown or blank falls back to Standard. */
export const resolveMode = (value: unknown): PosModeId => (isPosModeId(value) ? value : 'Standard');
