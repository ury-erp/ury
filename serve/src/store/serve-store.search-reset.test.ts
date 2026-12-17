import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../lib/menu-api', () => ({ getRestaurantMenu: vi.fn(async () => ({ items: [], categories: [] })) }))
vi.mock('../lib/order-api', () => ({ getTableOrder: vi.fn(async () => null) }))

import { DELIVERY, DINE_IN, TAKEAWAY } from '../data/order-types'
import { useServeStore } from './serve-store'

const store = () => useServeStore.getState()

describe('serve-store menu search reset', () => {
  beforeEach(() => {
    useServeStore.setState({
      posProfile: null,
      selectedOrderType: TAKEAWAY,
      selectedTable: null,
      selectedRoom: null,
      isUpdatingOrder: false,
      orderId: null,
      activeOrders: [],
      draftTable: null,
      needsReconcile: false,
      searchQuery: 'biryani',
    })
  })

  it('clears the search after an order is placed (resetOrderState)', () => {
    store().resetOrderState()
    expect(store().searchQuery).toBe('')
  })

  it('clears the search when the table order is cleared', () => {
    store().clearTableOrder()
    expect(store().searchQuery).toBe('')
  })

  it('clears the search when the draft is discarded', () => {
    store().discardDraft()
    expect(store().searchQuery).toBe('')
  })

  it('clears the search when moving to another table', () => {
    useServeStore.setState({ selectedTable: 'T1' })
    store().setSelectedTable('T2', 'Room', true)
    expect(store().searchQuery).toBe('')
  })

  it('keeps the search when the same table is selected again', () => {
    useServeStore.setState({ selectedTable: 'T1' })
    store().setSelectedTable('T1', 'Room', true)
    expect(store().searchQuery).toBe('biryani')
  })

  it('clears the search when the order type changes on a new order', () => {
    store().setSelectedOrderType(DELIVERY)
    expect(store().searchQuery).toBe('')
  })

  it('keeps the search when an invoice being edited changes order type', () => {
    useServeStore.setState({ isUpdatingOrder: true, orderId: 'INV-1', selectedOrderType: DINE_IN })
    store().setSelectedOrderType(TAKEAWAY)
    expect(store().searchQuery).toBe('biryani')
  })

  it('clears the search when a fresh takeaway order starts', () => {
    store().startTakeaway()
    expect(store().searchQuery).toBe('')
  })

  it('keeps typed text while searching', () => {
    store().setSearchQuery('mutton')
    expect(store().searchQuery).toBe('mutton')
  })
})
