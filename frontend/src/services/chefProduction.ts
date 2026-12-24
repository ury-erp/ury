import { call } from '@ury/core';
import type { ExecutionState, LinkState, ProductionBlockerLike } from '../components/production/productionStatus';

// Chef UI API (ury.ury.api.ury_chef_ui). Every quantity and every flag is
// computed on the server from the department Production Plans; this module
// only types and transports them.

const API = 'ury.ury.api.ury_chef_ui';

export type ProductionPolicy = 'PRE_PRODUCED' | 'MADE_TO_ORDER' | 'DIRECT_RETAIL' | 'BUNDLE';

export interface ChefQueueItem {
  /** Production Plan Item row; `null` for a sub-assembly that stock already covers (no plan row). */
  row_name: string | null;
  /** Stable React key: the row name, or `item:<code>` when there is no row. */
  row_key: string;
  item_code: string;
  item_name: string;
  stock_uom: string | null;
  /** Item Production Configuration policy of the item in this branch. */
  production_policy: ProductionPolicy | null;
  planned_qty: number;
  production_qty: number;
  is_sub_assembly: boolean;
  /** Sub-assembly: Production Qty starts as the parents' demand minus stock (it may be 0) and is re-derived when a parent changes. */
  derived_qty: boolean;
  last_weekday_qty: number | null;
  last_weekday_date: string | null;
  produced_qty: number | null;
  /** Server sizing for the quantity; null when the item has none. */
  sizing: ChefSizing | null;
}

/** How the suggested quantity was derived (batch-rounded, minimum applied). */
export interface ChefSizing {
  suggested_qty: number;
  block_demand: number;
  carried_shortfall: number;
  usable_stock: number;
  net_qty: number;
  rounded_qty: number;
  /** 1 when the batch minimum raised the quantity. */
  minimum_applied: number;
}

/** A department Production Plan payload. A block payload has the same keys. */
export type ChefPlanPayload = Omit<ChefDepartment, 'blocks'>;

/** One production time block of a block department (sequence order). */
export interface ChefBlock extends ChefPlanPayload {
  production_block: string;
  block_name: string;
  /** "HH:MM" */
  due_time: string;
  sequence: number;
  /** ISO datetime; shown in local time. */
  release_at: string;
  releasable: boolean;
  /** Server-translated reasons the block cannot be submitted yet. Empty when releasable. */
  release_reasons: string[];
  /** True until the block plan is refreshed at its release time. */
  indicative: boolean;
  refreshed_at: string | null;
  override_reason: string | null;
}

export interface ChefDepartment {
  department: string;
  department_warehouse: string | null;
  production_plan: string | null;
  docstatus: number | null;
  erpnext_status: string | null;
  production_state: string | null;
  link_state: LinkState;
  execution_state: ExecutionState | null;
  can_edit: boolean;
  can_submit: boolean;
  can_prepare: boolean;
  blockers: ProductionBlockerLike[];
  totals: { items: number; planned_qty: number; production_qty: number };
  items: ChefQueueItem[];
  /** Block payloads in sequence order; empty for a plain department. */
  blocks: ChefBlock[];
}

export interface ChefQueueResponse {
  branch: string | null;
  branches: string[];
  plan_date: string;
  sales_plan: string | null;
  sales_plan_status: string | null;
  departments: ChefDepartment[];
  totals: {
    /** Items with a production quantity above 0. */
    items_to_prepare: number;
    /** Those items in departments whose Prepare Production has completed. */
    items_prepared: number;
    production_qty: number;
    /** Distinct raw materials short in the department or the Store, for departments still to prepare. */
    material_shortages: number;
  };
}

export interface RawMaterialRow {
  item_code: string;
  item_name: string;
  stock_uom: string | null;
  required_qty: number;
  department_available: number;
  department_shortage: number;
  store_available: number;
  store_shortage: number;
}

export interface RawMaterialsResponse {
  production_plan: string;
  department: string;
  department_warehouse: string | null;
  store_warehouse: string | null;
  rows: RawMaterialRow[];
  blockers: ProductionBlockerLike[];
  totals: { items: number; short_items: number };
}

export interface PrepareResult {
  status: 'blocked' | 'processing' | 'already_processing';
  production_plan: string;
  state?: string;
  blockers?: ProductionBlockerLike[];
}

export interface BlockRefreshResult {
  production_plan: string;
  rows: unknown[];
  release: { releasable: boolean; reasons: string[]; release_at: string };
}

/** Read-only per-block split of a Sales Plan (get_sales_plan_block_preview). */
export interface SalesPlanBlockPreview {
  departments: Record<string, Array<{ production_block: string; block_name: string; due_time: string }>>;
  items: Record<string, Array<{ production_block: string; qty: number }>>;
}

const PREVIEW_API = 'ury.ury.api.ury_production_block_preview';

const unwrap = <T,>(res: unknown): T => ((res as { message?: T })?.message ?? res) as T;

export const chefProductionService = {
  async getProductionQueue(params: { planDate?: string; branch?: string | null }): Promise<ChefQueueResponse> {
    const res = await call.get<ChefQueueResponse>(`${API}.get_production_queue`, {
      plan_date: params.planDate,
      ...(params.branch ? { branch: params.branch } : {}),
    });
    return unwrap<ChefQueueResponse>(res);
  },

  async getDepartmentRawMaterials(productionPlan: string): Promise<RawMaterialsResponse> {
    const res = await call.get<RawMaterialsResponse>(`${API}.get_department_raw_materials`, {
      production_plan: productionPlan,
    });
    return unwrap<RawMaterialsResponse>(res);
  },

  async updateProductionQuantities(
    productionPlan: string,
    rows: Array<{ row_name: string | null; item_code: string; production_qty: number }>,
  ): Promise<{ production_plan: string; changed: number; warnings: string[] }> {
    const res = await call.post<{ production_plan: string; changed: number; warnings: string[] }>(
      `${API}.update_production_quantities`,
      { production_plan: productionPlan, rows: JSON.stringify(rows) },
    );
    return unwrap(res);
  },

  /** `overrideReason` releases a block plan before its release time; the server requires it then. */
  async submitProductionPlan(
    productionPlan: string,
    overrideReason?: string,
  ): Promise<{ production_plan: string; docstatus: number }> {
    const res = await call.post<{ production_plan: string; docstatus: number }>(`${API}.submit_production_plan`, {
      production_plan: productionPlan,
      ...(overrideReason ? { override_reason: overrideReason } : {}),
    });
    return unwrap(res);
  },

  async refreshBlockPlan(productionPlan: string): Promise<BlockRefreshResult> {
    const res = await call.post<BlockRefreshResult>(`${API}.refresh_block_production_plan`, {
      production_plan: productionPlan,
    });
    return unwrap<BlockRefreshResult>(res);
  },

  async getSalesPlanBlockPreview(salesPlan: string): Promise<SalesPlanBlockPreview> {
    const res = await call.get<SalesPlanBlockPreview>(`${PREVIEW_API}.get_sales_plan_block_preview`, {
      sales_plan: salesPlan,
    });
    return unwrap<SalesPlanBlockPreview>(res);
  },

  async prepareDepartmentProduction(productionPlan: string): Promise<PrepareResult> {
    const res = await call.post<PrepareResult>(`${API}.prepare_department_production`, {
      production_plan: productionPlan,
    });
    return unwrap<PrepareResult>(res);
  },
};
