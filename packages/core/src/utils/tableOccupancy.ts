export const TABLE_OCCUPANCY_EVENT = 'ury_table_occupancy_updated';

export interface TableOccupancyUpdate {
  name: string;
  occupied: number;
  latest_invoice_time: string | null;
  restaurant: string;
  restaurant_room: string;
  branch: string;
  disabled?: number;
}

export interface TableOccupancyTarget {
  name: string;
  occupied: number;
  latest_invoice_time: string | null;
  disabled?: number | null;
}

export interface TableOccupancyUpdateResult<T> {
  tables: T[];
  found: boolean;
  changed: boolean;
}

export function applyTableOccupancyUpdate<T extends TableOccupancyTarget>(
  tables: T[],
  update: TableOccupancyUpdate,
): TableOccupancyUpdateResult<T> {
  if (!update || !update.name || (update.occupied !== 0 && update.occupied !== 1)) {
    return { tables, found: false, changed: false };
  }

  const index = tables.findIndex((table) => table.name === update.name);
  if (index === -1) {
    return { tables, found: false, changed: false };
  }

  const current = tables[index];
  const disabled = update.disabled === undefined ? current.disabled : update.disabled;
  if (
    current.occupied === update.occupied &&
    current.latest_invoice_time === update.latest_invoice_time &&
    current.disabled === disabled
  ) {
    return { tables, found: true, changed: false };
  }

  const next = [...tables];
  next[index] = {
    ...current,
    occupied: update.occupied,
    latest_invoice_time: update.latest_invoice_time,
    disabled,
  };
  return { tables: next, found: true, changed: true };
}
