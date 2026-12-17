import { naturalCompare } from '@ury/core';
import type { Table } from './table-api';

export function parseMergedWith(mergedWith: string | null | undefined): string[] {
  if (!mergedWith) return [];
  return mergedWith
    .split(',')
    .map((name) => name.trim())
    .filter(Boolean);
}

export function isMergedTable(table: Table): boolean {
  return parseMergedWith(table.merged_with).length > 0;
}

export function isTableOccupied(table: Table | null | undefined): boolean {
  return Number(table?.occupied) === 1;
}

/**
 * URY Table `disabled=1` blocks NEW selection only — it never deletes or
 * orphans existing orders. Tolerant of missing values: backends that do not
 * return `disabled` yet are treated as enabled.
 */
export function isTableDisabled(table: Table | null | undefined): boolean {
  return Number(table?.disabled) === 1;
}

/**
 * Floor-grid visibility rule: free disabled tables disappear (no new orders
 * can start on them), occupied disabled tables stay so staff can open and
 * settle their active/historical orders.
 */
export function filterFloorTables(tables: Table[]): Table[] {
  return tables.filter((table) => !isTableDisabled(table) || isTableOccupied(table));
}

/** RN `canUnmergeTable`: every member of the merge cluster must be free. */
export function canUnmergeTable(table: Table, allTables: Table[]): boolean {
  if (!isMergedTable(table)) return false;
  const members = getMergeGroupMembers(table, allTables);
  const byName = new Map(allTables.map((row) => [row.name, row]));
  return members.every((name) => {
    const member = byName.get(name);
    return member ? !isTableOccupied(member) : false;
  });
}

/**
 * Table-level merge/unmerge affordances (RN `getTableActions` subset).
 * Serve does not offer bill-merge — only `merge_tables_batch` / `unmerge_tables`.
 */
export function getTableMergeActions(table: Table, allTables: Table[]) {
  return {
    showMerge: true,
    showUnmerge: canUnmergeTable(table, allTables),
  };
}

function buildAdjacency(tables: Table[]): Map<string, Set<string>> {
  const tableNames = new Set(tables.map((t) => t.name));
  const adjacency = new Map<string, Set<string>>();

  for (const table of tables) {
    if (!adjacency.has(table.name)) {
      adjacency.set(table.name, new Set());
    }
    for (const partner of parseMergedWith(table.merged_with)) {
      if (!tableNames.has(partner)) continue;
      adjacency.get(table.name)!.add(partner);
      if (!adjacency.has(partner)) {
        adjacency.set(partner, new Set());
      }
      adjacency.get(partner)!.add(table.name);
    }
  }

  return adjacency;
}

export function getMergeGroupMembers(table: Table, allTables: Table[]): string[] {
  const adjacency = buildAdjacency(allTables);
  const visited = new Set<string>();
  const members: string[] = [];
  const queue = [table.name];

  while (queue.length > 0) {
    const name = queue.shift()!;
    if (visited.has(name)) continue;
    visited.add(name);
    members.push(name);
    for (const neighbor of adjacency.get(name) ?? []) {
      if (!visited.has(neighbor)) {
        queue.push(neighbor);
      }
    }
  }

  return members.sort(naturalCompare);
}

export function formatMergedTableLabel(
  primary: string | null | undefined,
  mergedTables?: string | null
): string {
  if (!primary) return '';
  const partners = parseMergedWith(mergedTables);
  if (!partners.length) return primary;
  return [primary, ...partners.sort(naturalCompare)].join(' + ');
}

export function formatMergedTableLabelFromGroup(members: string[]): string {
  if (!members.length) return '';
  return [...members].sort(naturalCompare).join(' + ');
}

function buildMergeClusters(tables: Table[]): string[][] {
  if (tables.length === 0) return [];

  const adjacency = buildAdjacency(tables);
  const visited = new Set<string>();
  const clusters: string[][] = [];

  for (const table of tables) {
    if (visited.has(table.name)) continue;

    const neighbors = adjacency.get(table.name);
    const hasMergeLinks = neighbors && neighbors.size > 0;

    if (!hasMergeLinks) {
      clusters.push([table.name]);
      visited.add(table.name);
      continue;
    }

    const cluster: string[] = [];
    const queue = [table.name];
    while (queue.length > 0) {
      const name = queue.shift()!;
      if (visited.has(name)) continue;
      visited.add(name);
      cluster.push(name);
      for (const neighbor of adjacency.get(name) ?? []) {
        if (!visited.has(neighbor)) {
          queue.push(neighbor);
        }
      }
    }
    clusters.push(cluster.sort(naturalCompare));
  }

  clusters.sort((a, b) => naturalCompare(a[0], b[0]));
  return clusters;
}

export function getTableRenderGroups(tables: Table[]): Table[][] {
  const tableByName = new Map(tables.map((t) => [t.name, t]));
  return buildMergeClusters(tables).map((cluster) =>
    cluster
      .map((name) => tableByName.get(name))
      .filter((t): t is Table => Boolean(t))
  );
}

export function sortTablesByMergeGroups(tables: Table[]): Table[] {
  return getTableRenderGroups(tables).flat();
}
