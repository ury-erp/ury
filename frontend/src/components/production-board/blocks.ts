import { format, isValid, parseISO } from 'date-fns';
import type { ChefBlock, ChefDepartment } from '../../services/chefProduction';
import { __ } from '../../i18n';

/** First Draft block, else the last one (all submitted). */
export const defaultBlock = (blocks: ChefBlock[]): ChefBlock | undefined =>
  blocks.find((block) => block.docstatus === 0) ?? blocks[blocks.length - 1];

/** The block the user picked, falling back to the default when it is gone. */
export const selectedBlockOf = (dept: ChefDepartment, selectedName: string | undefined): ChefBlock | null => {
  if (dept.blocks.length === 0) return null;
  return dept.blocks.find((block) => block.production_block === selectedName) ?? defaultBlock(dept.blocks) ?? null;
};

export const blockLabel = (block: ChefBlock) => `${block.block_name} · ${block.due_time}`;

/** Release instant in the user's local time, HH:mm. */
export const localReleaseTime = (iso: string) => {
  const date = parseISO(iso);
  return isValid(date) ? format(date, 'HH:mm') : iso;
};

/** Reason shown beside a disabled Submit; undefined when Submit is not blocked by the block rules. */
export const blockSubmitBlockedReason = (block: ChefBlock): string | undefined => {
  if (block.can_submit || block.docstatus !== 0) return undefined;
  return block.release_reasons.join(' ') || __('This block cannot be submitted yet.');
};
