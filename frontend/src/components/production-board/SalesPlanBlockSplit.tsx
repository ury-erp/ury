import type { SalesPlanItem } from '../../services/salesPlan';
import type { SalesPlanBlockPreview } from '../../services/chefProduction';
import { __ } from '../../i18n';
import { formatQty } from './format';

export interface SalesPlanBlockSplitProps {
  department: string;
  items: SalesPlanItem[];
  preview: SalesPlanBlockPreview | null;
}

/**
 * Read-only per-block split of one department's items on the Sales Plan.
 * Renders nothing when the department has no blocks or no split items.
 */
export function SalesPlanBlockSplit({ department, items, preview }: SalesPlanBlockSplitProps) {
  const blocks = preview?.departments?.[department] ?? [];
  if (!preview || blocks.length === 0) return null;

  const rows = items
    .map((item) => ({ item, splits: preview.items?.[item.item_code] ?? [] }))
    .filter((row) => row.splits.length > 0);
  if (rows.length === 0) return null;

  const blockName = (productionBlock: string) =>
    blocks.find((block) => block.production_block === productionBlock)?.block_name ?? productionBlock;

  return (
    <details className="border-b border-hair px-[14px] py-2 text-xs">
      <summary className="cursor-pointer font-medium text-muted-foreground">
        {__('Blocks')} · {blocks.map((block) => `${block.block_name} ${block.due_time}`).join(', ')}
      </summary>
      <ul className="mt-2 space-y-1">
        {rows.map(({ item, splits }) => (
          <li key={item._rowKey} className="flex flex-wrap justify-between gap-2">
            <span className="text-foreground">{item.item_name || item.item_code}</span>
            <span className="tabular-nums text-text-tertiary">
              {splits.map((split) => `${blockName(split.production_block)} ${formatQty(split.qty)}`).join(' · ')}
            </span>
          </li>
        ))}
      </ul>
    </details>
  );
}
