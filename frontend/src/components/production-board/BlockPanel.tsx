import { RefreshCw } from 'lucide-react';
import { Badge, Button, Tabs, TabsList, TabsTrigger } from '@ury/ui';
import type { ChefBlock } from '../../services/chefProduction';
import { __ } from '../../i18n';
import { blockLabel, localReleaseTime } from './blocks';

export interface BlockPanelProps {
  blocks: ChefBlock[];
  selected: ChefBlock;
  refreshing: boolean;
  onSelect: (productionBlock: string) => void;
  onRefresh: () => void;
}

/**
 * Block tabs for a block department, plus the selected block's release
 * time and gate reasons. Refresh rebuilds a Draft block from current stock.
 */
export function BlockPanel({ blocks, selected, refreshing, onSelect, onRefresh }: BlockPanelProps) {
  return (
    <div className="space-y-2 border-b border-hair px-[14px] py-2">
      <Tabs value={selected.production_block} onValueChange={onSelect}>
        <TabsList aria-label={__('Production blocks')} className="flex-wrap">
          {blocks.map((block) => (
            <TabsTrigger key={block.production_block} value={block.production_block} className="py-1.5">
              <span>{blockLabel(block)}</span>
              <Badge size="tag" variant={block.docstatus === 1 ? 'tagSuccess' : 'default'}>
                {block.docstatus === 1 ? __('Submitted') : __('Draft')}
              </Badge>
              {block.indicative && (
                <Badge size="tag" variant="tagWarning">
                  {__('Indicative')}
                </Badge>
              )}
            </TabsTrigger>
          ))}
        </TabsList>
      </Tabs>

      <div className="flex flex-wrap items-center justify-between gap-3 text-xs">
        <div className="space-y-0.5">
          <p className="font-medium text-muted-foreground">
            {__('Releases at {0}', [localReleaseTime(selected.release_at)])}
          </p>
          {selected.release_reasons.length > 0 && (
            <ul className="space-y-0.5 text-warning">
              {selected.release_reasons.map((reason) => (
                <li key={reason}>{reason}</li>
              ))}
            </ul>
          )}
        </div>
        {selected.docstatus === 0 && (
          <Button variant="secondary" size="compactSm" className="gap-2" onClick={onRefresh} disabled={refreshing}>
            <RefreshCw className="h-3.5 w-3.5" />
            <span>{refreshing ? __('Refreshing...') : __('Refresh quantities')}</span>
          </Button>
        )}
      </div>
    </div>
  );
}
