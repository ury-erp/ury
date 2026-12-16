import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderHook, waitFor } from '@testing-library/react'

const getItemAvailabilityMock = vi.fn()
vi.mock('./availability-api', () => ({
  getItemAvailability: (...a: unknown[]) => getItemAvailabilityMock(...a),
}))

import { sortMenuItemsByAvailability, useMenuAvailability } from './use-menu-availability'

const ITEMS = [{ item: 'BIRYANI' }, { item: 'APPAM' }]

const availabilityFor = ({ item_code }: { item_code: string }) =>
  Promise.resolve({ item_code, sellable: item_code === 'BIRYANI', available_qty: null, reason_code: 'X' })

describe('useMenuAvailability', () => {
  beforeEach(() => {
    getItemAvailabilityMock.mockReset()
    getItemAvailabilityMock.mockImplementation(availabilityFor)
  })

  it('loads availability for the menu items', async () => {
    const { result } = renderHook(() => useMenuAvailability(ITEMS, 'B', 'C'))
    await waitFor(() => expect(Object.keys(result.current)).toHaveLength(2))
    expect(getItemAvailabilityMock).toHaveBeenCalledTimes(2)
  })

  it('refetches after the menu is emptied and reloaded with the same items', async () => {
    const { result, rerender } = renderHook(({ items }) => useMenuAvailability(items, 'B', 'C'), {
      initialProps: { items: ITEMS },
    })
    await waitFor(() => expect(Object.keys(result.current)).toHaveLength(2))

    // resetOrderState empties menuItems, then fetchMenuItems reloads the same list.
    rerender({ items: [] })
    await waitFor(() => expect(result.current).toEqual({}))
    rerender({ items: ITEMS })

    await waitFor(() => expect(Object.keys(result.current)).toHaveLength(2))
    expect(getItemAvailabilityMock).toHaveBeenCalledTimes(4)
  })

  it('does not refetch when re-rendered with the same items', async () => {
    const { result, rerender } = renderHook(({ items }) => useMenuAvailability(items, 'B', 'C'), {
      initialProps: { items: ITEMS },
    })
    await waitFor(() => expect(Object.keys(result.current)).toHaveLength(2))
    rerender({ items: [...ITEMS] })
    expect(getItemAvailabilityMock).toHaveBeenCalledTimes(2)
  })
})

describe('sortMenuItemsByAvailability', () => {
  it('puts available items first, then sold out, then unavailable', () => {
    const map = {
      A: { sellable: false, available_qty: null, reason_code: 'MISSING_BOM' },
      B: { sellable: true, available_qty: 0, reason_code: 'PLAN_EXHAUSTED' },
      C: { sellable: true, available_qty: null, reason_code: 'AVAILABLE' },
    } as never
    const items = ['A', 'B', 'C', 'D'].map((item) => ({ item, name: item }))
    expect(sortMenuItemsByAvailability(items, map).map((i) => i.item)).toEqual(['C', 'D', 'B', 'A'])
  })
})
