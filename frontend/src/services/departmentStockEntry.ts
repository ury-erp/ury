import { call } from '@ury/core';

const API = 'ury.ury.api.ury_department_stock_entry';

export const WASTAGE_DOCTYPE = 'URY Wastage';
export const CORRECTION_DOCTYPE = 'Stock Correction';
export type StockEntryDoctype = typeof WASTAGE_DOCTYPE | typeof CORRECTION_DOCTYPE;

export interface EntryDepartment {
  name: string;
  department_name: string;
  branch: string;
  company: string;
  warehouse: string;
}

export interface EntryPermissions {
  create: boolean;
  submit: boolean;
  cancel: boolean;
}

export interface DepartmentAccess {
  /** True for a department head, who only gets the departments they manage. */
  restricted: boolean;
  departments: EntryDepartment[];
  permissions: Record<StockEntryDoctype, EntryPermissions>;
}

export interface DepartmentItem {
  item_code: string;
  item_name: string;
  item_group: string;
  uom: string;
  current_qty: number;
  valuation_rate: number;
  /** Set for items made from a BOM: the cost URY Wastage values them at. */
  wastage_rate?: number;
  /** Batch or serial tracked: can only be recorded in Desk. */
  is_tracked: number;
}

export interface EntryItem {
  item_code: string;
  qty: number;
}

export interface SavedEntry {
  name: string;
  status: string;
  docstatus: number;
}

export interface StockCorrectionRow {
  name: string;
  department: string | null;
  branch: string;
  warehouse: string;
  posting_date: string;
  status: string;
  docstatus: number;
  owner: string;
  item_count: number;
  correction_type?: string | null;
  amount_difference: number | null;
}

export interface StockCorrectionDoc {
  name: string;
  department?: string;
  set_warehouse?: string;
  correction_type?: string;
  posting_date: string;
  posting_time: string;
  edit_posting_date: number;
  status: string;
  docstatus: number;
  owner: string;
  error?: string;
  items: {
    item_code: string;
    item_name?: string;
    qty: number;
    current_qty: number;
    quantity_difference: number;
    amount_difference: number;
  }[];
  correction_stock_entries?: { item_code: string; stock_entry: string }[];
}

interface SaveParams {
  department: string;
  items: EntryItem[];
  /** Set to update an existing draft. */
  name?: string;
  submit: boolean;
}

const unwrap = <T>(response: { message?: T }): T => response.message as T;

const saveParams = <T extends SaveParams>({ items, submit, ...rest }: T) => ({
  ...rest,
  items: JSON.stringify(items),
  submit: submit ? 1 : 0,
});

export const departmentStockEntryService = {
  async getDepartments(): Promise<DepartmentAccess> {
    return unwrap(await call.get(`${API}.get_departments`));
  },

  async getItems(department: string, postingDate?: string, postingTime?: string): Promise<DepartmentItem[]> {
    return unwrap(
      await call.get(`${API}.get_department_items`, {
        department,
        ...(postingDate ? { posting_date: postingDate, posting_time: postingTime } : {}),
      })
    );
  },

  async saveWastage(params: SaveParams & { reason_category: string; reason_notes?: string }): Promise<SavedEntry> {
    return unwrap(await call.post(`${API}.save_wastage`, saveParams(params)));
  },

  async saveStockCorrection(
    params: SaveParams & { posting_date?: string; posting_time?: string }
  ): Promise<SavedEntry> {
    return unwrap(await call.post(`${API}.save_stock_correction`, saveParams(params)));
  },

  async cancelEntry(doctype: StockEntryDoctype, name: string): Promise<SavedEntry> {
    return unwrap(await call.post(`${API}.cancel_entry`, { doctype, name }));
  },

  async listStockCorrections(filters: {
    branch: string;
    department?: string;
    from_date: string;
    to_date: string;
  }): Promise<StockCorrectionRow[]> {
    return unwrap(await call.get(`${API}.list_stock_corrections`, filters));
  },

  async getStockCorrection(name: string): Promise<StockCorrectionDoc> {
    return unwrap(await call.get('frappe.client.get', { doctype: CORRECTION_DOCTYPE, name }));
  },
};
