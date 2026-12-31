import { DOCTYPES } from '../data/doctypes';
import { db, call, naturalCompare } from '@ury/core';

export function extractErrorMessage(error: any, fallback = 'Failed to process reservation.'): string {
  if (!error) return fallback;

  if (typeof error === 'object' && error !== null) {
    if ('_server_messages' in error && typeof (error as any)._server_messages === 'string') {
      try {
        const messages = JSON.parse((error as any)._server_messages);
        if (Array.isArray(messages) && messages.length > 0) {
          const messageObj = typeof messages[0] === 'string' ? JSON.parse(messages[0]) : messages[0];
          if (messageObj && messageObj.message) {
            return messageObj.message.replace(/<[^>]*>?/gm, '').trim();
          }
        }
      } catch {}
    }

    if ('message' in error && typeof (error as any).message === 'string') {
      const msg = (error as any).message;
      if (msg.includes('_server_messages')) {
        try {
          const parsed = JSON.parse(msg);
          return extractErrorMessage(parsed, fallback);
        } catch {}
      }
      return msg.replace(/<[^>]*>?/gm, '').trim();
    }
  }

  if (error instanceof Error && error.message) {
    return error.message.replace(/<[^>]*>?/gm, '').trim();
  }

  if (typeof error === 'string') {
    return error.replace(/<[^>]*>?/gm, '').trim();
  }

  return fallback;
}

export interface Room {
  name: string;
  branch: string;
  disabled?: number | null;
}

export interface BranchReservationSettings {
  enable_reservation: number;
  buffer_time: number;
  grace_period: number;
  avg_table_time_last_day: number;
  avg_table_time_last_week: number;
  calculated_duration: number;
}

export interface TableReservation {
  name: string;
  branch: string;
  reserved_table: string;
  customer: string;
  customer_name?: string;
  customer_phone?: string;
  no_of_pax?: number;
  reserved_at: string;
  comments?: string;
  status: 'Requested' | 'Confirmed' | 'Completed' | 'Cancelled' | 'No Show';
  is_lock_window_active?: boolean;
  buffer_minutes?: number;
  grace_minutes?: number;
  duration_minutes?: number;
  lock_start_time?: string;
}

export interface Table {
  name: string;
  occupied: number;
  /** URY Table `disabled` check field; absent/0 = operational. Optional so rows fetched before the field exists still type-check. */
  disabled?: number | null;
  latest_invoice_time: string | null;
  is_take_away: number;
  restaurant_room: string;
  table_shape: 'Circle' | 'Square' | 'Rectangle';
  merged_with?: string | null;
  no_of_seats?: number;
  layout_x?: number;
  layout_y?: number;
  minimum_seating?: number;
}


export async function getRestaurantMenu(posProfile: string, room?: string | null) {
  const params: Record<string, string> = { pos_profile: posProfile };
  if (room) {
    params.room = room;
  }
  const res = await call.get('ury.ury_pos.api.getRestaurantMenu', params);
  return res.message;
}

/** The enabled rooms of the branch that the user's counter covers. */
export async function getRooms(branch: string): Promise<Room[]> {
  const response = await call.get<{ message: Room[] }>('ury.ury_pos.api.getRoom', { branch });
  return response.message;
}

export async function getTableCount(room: string, branch?: string): Promise<number> {
  const filters = [
    ['restaurant_room', '=', room],
    ...(branch ? [['branch', '=', branch]] : []),
  ];
  // Count via getDocList (not getCount) so the badge matches the operational
  // floor grid: disabled free tables are hidden there, while disabled tables
  // with an active order stay visible for settlement.
  const rows = (await db.getDocList(DOCTYPES.URY_TABLE, {
    fields: ['name', 'occupied', 'disabled'],
    filters: filters as any,
    limit: 0,
    asDict: true,
  })) as Array<{ occupied?: number; disabled?: number | null }>;
  return rows.filter((row) => row.occupied === 1 || Number(row.disabled) !== 1).length;
}
export async function getTables(room: string): Promise<Table[]> {
  const tables = await db.getDocList(DOCTYPES.URY_TABLE, {
    fields: [
      'name',
      'occupied',
      'disabled',
      'latest_invoice_time',
      'is_take_away',
      'restaurant_room',
      'table_shape',
      'merged_with',
      'no_of_seats',
      'layout_x',
      'layout_y',
      'minimum_seating'
    ],
    filters: [['restaurant_room', '=', room]],
    limit: 0,
    asDict: true,
  });

  return tables as Table[];
}

const TABLE_LIST_FIELDS = [
  'name',
  'occupied',
  'disabled',
  'latest_invoice_time',
  'is_take_away',
  'restaurant_room',
  'table_shape',
  'merged_with',
  'no_of_seats',
  'layout_x',
  'layout_y',
  'minimum_seating',
] as const;

export async function getVacantTablesForBranch(
  branch: string,
  excludeTable?: string
): Promise<Table[]> {
  const filters: Array<[string, string, string | number | string[]]> = [
    ['branch', '=', branch],
    ['occupied', '=', 0],
    ['restaurant_room', 'in', (await getRooms(branch)).map((room) => room.name)],
  ];

  const tables = await db.getDocList(DOCTYPES.URY_TABLE, {
    fields: [...TABLE_LIST_FIELDS],
    filters,
    orderBy: { field: 'restaurant_room', order: 'asc' },
    limit: 0,
    asDict: true,
  } as unknown as Parameters<typeof db.getDocList>[1]);

  const rows = tables as Table[];
  // Strict exclusion: a disabled table is never a valid transfer
  // destination, regardless of vacancy.
  const enabled = rows.filter((table) => Number(table.disabled) !== 1);
  const vacant = excludeTable ? enabled.filter((table) => table.name !== excludeTable) : enabled;

  return vacant.sort(
    (a, b) =>
      a.restaurant_room.localeCompare(b.restaurant_room) || naturalCompare(a.name, b.name)
  );
}


export async function updateTableLayout(name: string, data: Partial<Table>) {
  return db.updateDoc(DOCTYPES.URY_TABLE, name, data);
}

export async function mergeTablesBatch(anchor: string, tables: string[]) {
  return call.post('ury.ury.doctype.ury_order.ury_order.merge_tables_batch', {
    anchor_table: anchor,
    tables,
  });
}

export async function unmergeTables(table: string) {
  return call.post('ury.ury.doctype.ury_order.ury_order.unmerge_tables', {
    table,
  });
}


export async function getBranchReservationSettings(branch: string): Promise<BranchReservationSettings> {
  const { call } = await import('@ury/core');

  const response = await call.get(
    'ury.ury.api.table_reservation.get_branch_reservation_settings',
    { branch }
  );

  return response.message ?? {
    enable_reservation: 0,
    buffer_time: 30,
    grace_period: 15,
    avg_table_time_last_day: 0,
    avg_table_time_last_week: 0,
    calculated_duration: 90,
  };
}

export async function checkTableReservation(table: string): Promise<TableReservation | null> {
  const { call } = await import('@ury/core');

  const response = await call.get(
    'ury.ury.api.table_reservation.check_table_reservation',
    { table }
  );

  return response.message ?? null;
}

export async function createTableReservation(data: {
  table: string;
  customer: string;
  customer_name?: string;
  customer_phone: string;
  no_of_pax: number;
  reserved_at: string;
  notes?: string;
  branch?: string;
}) {
  const { call } = await import('@ury/core');

  const response = await call.post(
    'ury.ury.api.table_reservation.create_table_reservation',
    {
      table: data.table,
      customer: data.customer,
      customer_name: data.customer_name,
      customer_phone: data.customer_phone,
      no_of_pax: data.no_of_pax,
      reserved_at: data.reserved_at,
      notes: data.notes,
      branch: data.branch,
    }
  );

  return response.message;
}

export async function updateTableReservation(data: {
  reservation_name: string;
  table?: string;
  customer?: string;
  customer_name?: string;
  customer_phone?: string;
  no_of_pax?: number;
  reserved_at?: string;
  notes?: string;
  branch?: string;
}) {
  const { call } = await import('@ury/core');

  const response = await call.post(
    'ury.ury.api.table_reservation.update_table_reservation',
    data
  );

  return response.message;
}

export async function updateTableReservationStatus(reservationName: string, status: string, posInvoice?: string) {
  const { call } = await import('@ury/core');

  const response = await call.post(
    'ury.ury.api.table_reservation.update_reservation_status',
    {
      reservation_name: reservationName,
      status,
      pos_invoice: posInvoice,
    }
  );

  return response.message;
}

export async function getActiveReservations(branch?: string, date?: string): Promise<TableReservation[]> {
  const { call } = await import('@ury/core');

  const response = await call.get('ury.ury.api.table_reservation.get_active_reservations', {
    branch: branch || undefined,
    date: date || undefined,
  });
  return response.message ?? [];
}

export async function getAvailableTablesForReservation(
  branch: string,
  reservedAt: string,
  excludeReservation?: string
): Promise<Table[]> {
  const { call } = await import('@ury/core');

  const response = await call.get(
    'ury.ury.api.table_reservation.get_available_tables_for_reservation',
    {
      branch,
      reserved_at: reservedAt,
      exclude_reservation: excludeReservation || undefined,
    }
  );
  return response.message ?? [];
}
