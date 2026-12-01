import { naturalCompare } from '@ury/core';
import type { Table, TableReservation } from './table-api';

export function formatReservationTime(reservedAt?: string | null): string {
  if (!reservedAt) return '';
  try {
    const d = new Date(reservedAt.replace(' ', 'T'));
    if (!isNaN(d.getTime())) {
      const timeStr = d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit', hour12: true });
      const today = new Date();
      const isToday =
        d.getFullYear() === today.getFullYear() &&
        d.getMonth() === today.getMonth() &&
        d.getDate() === today.getDate();
      if (isToday) {
        return timeStr;
      }
      return `${d.toLocaleDateString([], { month: 'short', day: 'numeric' })} at ${timeStr}`;
    }
    return reservedAt;
  } catch {
    return reservedAt;
  }
}

export function isReservationLockWindowActive(
  res: TableReservation | null | undefined,
  defaultBufferMinutes = 0
): boolean {
  if (!res || res.status !== 'Confirmed') return false;

  const buf = res.buffer_minutes ?? defaultBufferMinutes;

  if (res.reserved_at) {
    try {
      const resDate = new Date(res.reserved_at.replace(' ', 'T'));
      if (!isNaN(resDate.getTime())) {
        const now = new Date();
        const lockStart = new Date(resDate.getTime() - buf * 60 * 1000);
        return now >= lockStart;
      }
    } catch (_e) {
      // Ignore date parsing error
    }
  }

  return Boolean(res.is_lock_window_active);
}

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

export function isTableDisabled(table: Pick<Table, 'disabled'>): boolean {
  return Number(table?.disabled) === 1;
}

/**
 * Operational floor-grid visibility: a disabled table is hidden only while it
 * is free. A disabled table with an active order stays visible so staff can
 * open and settle it (disabling never orphans existing orders), and a
 * re-enabled table reappears on the next refresh.
 */
export function isOperationalTableVisible(table: Table): boolean {
  return table.occupied === 1 || !isTableDisabled(table);
}

export function filterOperationalTables(tables: Table[]): Table[] {
  return tables.filter(isOperationalTableVisible);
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
