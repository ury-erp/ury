import { describe, expect, it } from 'vitest'
import {
  canUnmergeTable,
  filterFloorTables,
  formatMergedTableLabel,
  formatMergedTableLabelFromGroup,
  getMergeGroupMembers,
  getTableMergeActions,
  getTableRenderGroups,
  isTableDisabled,
  sortTablesByMergeGroups,
} from './table-utils'
import type { Table } from './table-api'

const base = {
  latest_invoice_time: null,
  is_take_away: 0,
  restaurant_room: 'A',
  table_shape: 'Square' as const,
}

const freeTable = (name: string, extra?: Partial<Table>): Table => ({
  ...base,
  name,
  occupied: 0,
  ...extra,
})

describe('disabled tables (floor visibility + new-selection rule)', () => {
  it('flags only explicit disabled=1 as disabled', () => {
    expect(isTableDisabled(freeTable('T1', { disabled: 1 }))).toBe(true)
    expect(isTableDisabled(freeTable('T1', { disabled: 0 }))).toBe(false)
    // Older backends that do not return the field stay selectable.
    expect(isTableDisabled(freeTable('T1'))).toBe(false)
    expect(isTableDisabled(null)).toBe(false)
  })

  it('drops free disabled tables from the floor list', () => {
    const tables = [freeTable('T1'), freeTable('T2', { disabled: 1 }), freeTable('T3')]
    expect(filterFloorTables(tables).map((t) => t.name)).toEqual(['T1', 'T3'])
  })

  it('keeps occupied disabled tables so their active orders stay reachable', () => {
    const tables = [
      freeTable('T1'),
      freeTable('T9', { disabled: 1, occupied: 1, latest_invoice_time: '2026-11-30 10:00:00' }),
    ]
    expect(filterFloorTables(tables).map((t) => t.name)).toEqual(['T1', 'T9'])
  })

  it('keeps free enabled tables alongside occupied disabled ones', () => {
    const tables = [
      freeTable('T9', { disabled: 1, occupied: 1, latest_invoice_time: '2026-11-30 10:00:00' }),
      freeTable('T1'),
    ]
    expect(filterFloorTables(tables).map((t) => t.name)).toEqual(['T9', 'T1'])
  })
})

describe('sortTablesByMergeGroups', () => {
  it('keeps free tables stable', () => {
    const tables = [
      { name: 'T2', occupied: 0, restaurant_room: 'A' },
      { name: 'T1', occupied: 0, restaurant_room: 'A' },
    ] as Table[]
    const sorted = sortTablesByMergeGroups(tables)
    expect(sorted.map((t) => t.name)).toEqual(['T1', 'T2'])
  })
})

describe('table merge/unmerge actions (tables only)', () => {
  it('always offers merge; unmerge only when cluster is free', () => {
    const freeMerged: Table[] = [
      { ...base, name: 'T1', occupied: 0, merged_with: 'T2' },
      { ...base, name: 'T2', occupied: 0, merged_with: 'T1' },
    ]
    expect(getTableMergeActions(freeMerged[0], freeMerged)).toEqual({
      showMerge: true,
      showUnmerge: true,
    })
    expect(canUnmergeTable(freeMerged[0], freeMerged)).toBe(true)
  })

  it('hides unmerge when any cluster member is occupied', () => {
    const mixed: Table[] = [
      { ...base, name: 'T1', occupied: 1, merged_with: 'T2' },
      { ...base, name: 'T2', occupied: 0, merged_with: 'T1' },
    ]
    expect(getTableMergeActions(mixed[0], mixed).showUnmerge).toBe(false)
    expect(canUnmergeTable(mixed[0], mixed)).toBe(false)
  })
})

describe('natural table-name ordering', () => {
  it('orders free tables naturally (T1 < T2 < T10)', () => {
    const tables = ['T10', 'T2', 'T1'].map((name) => freeTable(name))
    expect(sortTablesByMergeGroups(tables).map((t) => t.name)).toEqual(['T1', 'T2', 'T10'])
  })

  it('orders takeaway tables naturally (Takeaway1 < Takeaway2 < Takeaway10)', () => {
    const tables = ['Takeaway10', 'Takeaway2', 'Takeaway1'].map((name) => freeTable(name))
    expect(sortTablesByMergeGroups(tables).map((t) => t.name)).toEqual([
      'Takeaway1',
      'Takeaway2',
      'Takeaway10',
    ])
  })

  it('compares every numeric section, not just the first (A1B2 < A1B10 < A2B1 < A10B1)', () => {
    const tables = ['A1B10', 'A10B1', 'A1B2', 'A2B1'].map((name) => freeTable(name))
    expect(sortTablesByMergeGroups(tables).map((t) => t.name)).toEqual([
      'A1B2',
      'A1B10',
      'A2B1',
      'A10B1',
    ])
  })

  it('orders case-insensitively and breaks case-only ties deterministically', () => {
    const tables = ['t2', 'T10', 't1', 'T1'].map((name) => freeTable(name))
    // 'T1' vs 't1' is a collator tie under sensitivity 'base'; the code-unit
    // tie-break puts 'T1' first. 't2' precedes 'T10' numerically regardless of case.
    expect(sortTablesByMergeGroups(tables).map((t) => t.name)).toEqual(['T1', 't1', 't2', 'T10'])
  })

  it('sorts empty names first without throwing', () => {
    const tables = ['T2', '', 'T10'].map((name) => freeTable(name))
    expect(sortTablesByMergeGroups(tables).map((t) => t.name)).toEqual(['', 'T2', 'T10'])
  })

  it('orders merge-cluster members naturally', () => {
    const tables = [
      freeTable('T1', { merged_with: 'T10, T3' }),
      freeTable('T10'),
      freeTable('T3'),
    ]
    expect(getMergeGroupMembers(tables[0], tables)).toEqual(['T1', 'T3', 'T10'])
  })

  it('orders merge clusters by first member naturally (T2 cluster before T10)', () => {
    const tables = [
      freeTable('T10'),
      freeTable('T2', { merged_with: 'T3' }),
      freeTable('T3', { merged_with: 'T2' }),
    ]
    const groups = getTableRenderGroups(tables).map((group) => group.map((t) => t.name))
    expect(groups).toEqual([
      ['T2', 'T3'],
      ['T10'],
    ])
    expect(sortTablesByMergeGroups(tables).map((t) => t.name)).toEqual(['T2', 'T3', 'T10'])
  })

  it('builds merged labels with naturally ordered partners', () => {
    expect(formatMergedTableLabel('T1', 'T10, T2')).toBe('T1 + T2 + T10')
  })

  it('builds merged labels from a group in natural order', () => {
    expect(formatMergedTableLabelFromGroup(['T10', 'T2', 'T1'])).toBe('T1 + T2 + T10')
    expect(formatMergedTableLabelFromGroup([])).toBe('')
  })
})
