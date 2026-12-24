import React, { useMemo, useState } from 'react';
import { Checkbox, DataTable, DataTableColumn, Input } from '@ury/ui';
import { formatCurrency } from '@ury/core';
import { DepartmentItem } from '../../services/departmentStockEntry';
import { EntryKind, EntryValues, formatQty, isEntered, isValidQuantity, rowValue } from './entryQuantities';
import { __ } from '../../i18n';

interface EntryItemsTableProps {
  kind: EntryKind;
  items: DepartmentItem[];
  values: EntryValues;
  onChange: (itemCode: string, value: string) => void;
  isLoading: boolean;
  disabled: boolean;
}

export const EntryItemsTable: React.FC<EntryItemsTableProps> = ({
  kind,
  items,
  values,
  onChange,
  isLoading,
  disabled,
}) => {
  const [search, setSearch] = useState('');
  const [hideZero, setHideZero] = useState(false);
  const isCorrection = kind === 'correction';

  const visibleItems = useMemo(() => {
    const term = search.trim().toLowerCase();
    return items.filter((item) => {
      const matches = !term || `${item.item_name} ${item.item_code} ${item.item_group}`.toLowerCase().includes(term);
      // Rows already filled in stay visible, so nothing is saved out of sight.
      return matches && (!hideZero || item.current_qty !== 0 || isEntered(values, item.item_code));
    });
  }, [items, search, hideZero, values]);

  const isOverStock = (item: DepartmentItem) =>
    !isCorrection && isEntered(values, item.item_code) && Number(values[item.item_code]) > item.current_qty;

  const quantityLabel = isCorrection ? __('Counted qty') : __('Wasted qty');

  const columns: DataTableColumn<DepartmentItem>[] = [
    {
      key: 'item_name',
      header: __('Item'),
      render: (item) => (
        <>
          <div className="font-medium text-foreground">{item.item_name}</div>
          <div className="text-[11px] text-text-tertiary">{item.item_group}</div>
        </>
      ),
    },
    { key: 'uom', header: __('UOM') },
    {
      key: 'current_qty',
      header: __('In stock'),
      align: 'right',
      render: (item) => formatQty(item.current_qty),
    },
    {
      key: 'qty',
      header: quantityLabel,
      align: 'right',
      render: (item) => {
        const text = values[item.item_code] ?? '';
        return (
          <Input
            type="number"
            inputMode="decimal"
            min={0}
            step="any"
            size="compact"
            className="ms-auto w-24 text-end"
            aria-label={`${quantityLabel}: ${item.item_name}`}
            title={item.is_tracked ? __('Tracked by batch or serial number. Record it in Desk.') : undefined}
            value={text}
            variant={isEntered(values, item.item_code) && !isValidQuantity(kind, text) ? 'error' : 'default'}
            disabled={disabled || Boolean(item.is_tracked)}
            onChange={(event) => onChange(item.item_code, event.target.value)}
            onWheel={(event) => event.currentTarget.blur()}
          />
        );
      },
    },
    ...(isCorrection
      ? [
          {
            key: 'difference',
            header: __('Difference'),
            align: 'right' as const,
            render: (item: DepartmentItem) =>
              isEntered(values, item.item_code)
                ? formatQty(Number(values[item.item_code]) - item.current_qty)
                : '-',
          },
        ]
      : []),
    {
      key: 'value',
      header: isCorrection ? __('Value difference') : __('Value'),
      align: 'right',
      render: (item) =>
        isEntered(values, item.item_code) ? formatCurrency(rowValue(kind, item, values[item.item_code])) : '-',
    },
  ];

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-3">
        <Input
          type="search"
          variant="search"
          className="max-w-xs"
          placeholder={__('Search items')}
          aria-label={__('Search items')}
          value={search}
          onChange={(event) => setSearch(event.target.value)}
        />
        <label className="flex items-center gap-2 text-xs text-muted-foreground">
          <Checkbox size="sm" checked={hideZero} onChange={(event) => setHideZero(event.target.checked)} />
          {__('Hide zero stock')}
        </label>
        <span className="ms-auto text-xs text-text-tertiary">
          {__('{0} of {1} items', [visibleItems.length, items.length])}
        </span>
      </div>
      <DataTable
        columns={columns}
        rows={visibleItems}
        isLoading={isLoading}
        emptyMessage={__('No items found in this department.')}
        rowTone={(item) => (isOverStock(item) ? 'danger' : undefined)}
      />
    </div>
  );
};
