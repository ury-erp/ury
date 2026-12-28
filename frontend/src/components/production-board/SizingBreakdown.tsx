import { Fragment } from 'react';
import type { ChefSizing } from '../../services/chefProduction';
import { __ } from '../../i18n';
import { formatQty } from './format';

/** Expandable breakdown of how the suggested quantity was sized. */
export function SizingBreakdown({ sizing, uom }: { sizing: ChefSizing | null; uom: string | null }) {
  if (!sizing) return null;
  const rows: Array<[string, string]> = [
    [__('Demand'), `${formatQty(sizing.block_demand)} ${uom ?? ''}`],
    [__('Carried in'), `${formatQty(sizing.carried_shortfall)} ${uom ?? ''}`],
    [__('Usable stock'), `${formatQty(sizing.usable_stock)} ${uom ?? ''}`],
    [__('Net'), `${formatQty(sizing.net_qty)} ${uom ?? ''}`],
    [__('Rounded (batch)'), `${formatQty(sizing.rounded_qty)} ${uom ?? ''}`],
    [__('Minimum applied'), sizing.minimum_applied ? __('Yes') : __('No')],
    [__('Suggested'), `${formatQty(sizing.suggested_qty)} ${uom ?? ''}`],
  ];
  return (
    <details className="mt-1 text-xs">
      <summary className="cursor-pointer select-none text-primary hover:underline">{__('Sizing')}</summary>
      <dl className="mt-1 grid grid-cols-[auto_auto] gap-x-4 gap-y-0.5 text-text-tertiary">
        {rows.map(([label, value]) => (
          <Fragment key={label}>
            <dt>{label}</dt>
            <dd className="text-end tabular-nums text-foreground">{value}</dd>
          </Fragment>
        ))}
      </dl>
    </details>
  );
}
