import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const { menuItem, storeState, storeMocks } = vi.hoisted(() => {
  const menuItem = {
    id: 'ITEM-BIR',
    item: 'ITEM-BIR',
    item_name: 'Chicken Biryani',
    name: 'Chicken Biryani',
    price: 250,
    image: null as string | null,
    course: 'Main',
    course_label: 'Main',
    special_dish: 0 as const,
  }
  const storeState = {
    activeOrders: [] as Array<
      typeof menuItem & { quantity: number; uniqueId: string; invoiceItemName?: string; comment?: string }
    >,
    selectedItem: null as typeof menuItem | null,
  }
  const storeMocks = {
    addToOrder: vi.fn((item: typeof menuItem & { quantity: number; comment?: string }) => {
      const existing = storeState.activeOrders.find(
        (row) =>
          row.item === item.item &&
          !row.invoiceItemName &&
          (row.comment || '') === (item.comment || '')
      )
      if (existing) {
        storeState.activeOrders = storeState.activeOrders.map((row) =>
          row.uniqueId === existing.uniqueId
            ? { ...row, quantity: row.quantity + item.quantity }
            : row
        )
      } else {
        storeState.activeOrders = [
          ...storeState.activeOrders,
          { ...item, uniqueId: `draft|${storeState.activeOrders.length}` },
        ]
      }
    }),
    removeFromOrder: vi.fn((uniqueId: string) => {
      storeState.activeOrders = storeState.activeOrders.filter((row) => row.uniqueId !== uniqueId)
    }),
    updateQuantity: vi.fn((uniqueId: string, quantity: number) => {
      storeState.activeOrders = storeState.activeOrders.map((row) =>
        row.uniqueId === uniqueId ? { ...row, quantity } : row
      )
    }),
    updateItemComment: vi.fn((uniqueId: string, comment: string) => {
      storeState.activeOrders = storeState.activeOrders.map((row) =>
        row.uniqueId === uniqueId ? { ...row, comment } : row
      )
    }),
    fetchMenuItems: vi.fn(),
    setSelectedItem: vi.fn((item: typeof menuItem | null) => {
      storeState.selectedItem = item
    }),
    setSelectedCategory: vi.fn(),
    setSearchQuery: vi.fn(),
    setQuickFilter: vi.fn(),
  }
  return { menuItem, storeState, storeMocks }
})

const storeMock = {
  menuItems: [menuItem],
  menuLoading: false,
  selectedCategory: '',
  setSelectedCategory: storeMocks.setSelectedCategory,
  searchQuery: '',
  setSearchQuery: storeMocks.setSearchQuery,
  categories: [{ name: 'Main', label: 'Main' }],
  fetchMenuItems: storeMocks.fetchMenuItems,
  addToOrder: storeMocks.addToOrder,
  removeFromOrder: storeMocks.removeFromOrder,
  updateQuantity: storeMocks.updateQuantity,
  updateItemComment: storeMocks.updateItemComment,
  get activeOrders() {
    return storeState.activeOrders
  },
  setSelectedItem: storeMocks.setSelectedItem,
  get selectedItem() {
    return storeState.selectedItem
  },
  isOrderInteractionDisabled: () => false,
  quickFilter: 'all',
  setQuickFilter: storeMocks.setQuickFilter,
  posProfile: { show_image: 0, branch: 'BR', company: 'CO' },
}

vi.mock('../store/serve-store', () => ({
  useServeStore: Object.assign(() => storeMock, { getState: () => storeMock }),
}))

vi.mock('../lib/availability-api', () => ({
  getItemAvailability: vi.fn().mockResolvedValue({ sellable: true, available_qty: 99 }),
  getAvailabilityMessage: vi.fn(),
}))

vi.mock('@ury/core', async () => {
  const actual = await vi.importActual<typeof import('@ury/core')>('@ury/core')
  return {
    ...actual,
    formatCurrency: (n: number) => `Rs. ${n}`,
    db: { getDoc: vi.fn().mockResolvedValue({ item: 'ITEM-BIR' }) },
  }
})

import ServeMenu from './ServeMenu'

function getCard() {
  return screen.getByRole('button', { name: /Chicken Biryani\. Options available/ })
}

/** jsdom lacks PointerEvent and createEvent drops clientX — synthesize both. */
function dispatchPointer(
  target: Element,
  type: 'pointerdown' | 'pointermove' | 'pointerup' | 'pointercancel',
  coords: { x: number; y: number }
) {
  const event = new MouseEvent(type, {
    bubbles: true,
    cancelable: true,
    button: 0,
    buttons: type === 'pointerup' || type === 'pointercancel' ? 0 : 1,
    clientX: coords.x,
    clientY: coords.y,
  })
  Object.defineProperty(event, 'pointerType', { value: 'touch' })
  fireEvent(target, event)
}

describe('ServeMenu quantity ergonomics', () => {
  beforeEach(() => {
    storeState.activeOrders = []
    storeState.selectedItem = null
    storeMocks.addToOrder.mockReset()
    storeMocks.removeFromOrder.mockReset()
    storeMocks.updateQuantity.mockReset()
    storeMocks.updateItemComment.mockReset()
    storeMocks.fetchMenuItems.mockReset()
    storeMocks.setSelectedItem.mockClear()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('single tap quick-adds exactly once and Options overlay is gone', async () => {
    const user = userEvent.setup()
    render(<ServeMenu canAddItems />)

    await user.click(getCard())
    expect(storeMocks.addToOrder).toHaveBeenCalledTimes(1)
    expect(storeMocks.addToOrder).toHaveBeenCalledWith(
      expect.objectContaining({ item: 'ITEM-BIR', quantity: 1 })
    )
    expect(
      screen.queryByRole('button', { name: 'Options for Chicken Biryani' })
    ).not.toBeInTheDocument()
    expect(getCard()).toHaveAttribute('aria-keyshortcuts', 'Shift+Enter')
  })

  it('double-click opens the configurator and rolls back the accidental quick-add', async () => {
    const user = userEvent.setup()
    const { rerender } = render(<ServeMenu canAddItems />)

    await user.dblClick(getCard())
    // The first click of a double-click quick-adds one item; the dialog open then
    // rolls that accidental add back so the cart is unchanged.
    expect(storeMocks.addToOrder).toHaveBeenCalledTimes(1)
    expect(storeMocks.removeFromOrder).toHaveBeenCalledTimes(1)
    expect(storeMocks.setSelectedItem).toHaveBeenCalledWith(
      expect.objectContaining({ item: 'ITEM-BIR' })
    )

    rerender(<ServeMenu canAddItems />)
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Add to order' })).toBeInTheDocument()
    })
    expect(screen.getByRole('spinbutton', { name: 'Quantity' })).toHaveValue(1)
  })

  it('pre-fills the configurator with the current draft quantity and updates the existing line', async () => {
    const user = userEvent.setup()
    storeState.activeOrders = [
      { ...menuItem, quantity: 2, uniqueId: 'draft|1', comment: '' },
    ]
    const { rerender } = render(<ServeMenu canAddItems />)

    await user.dblClick(getCard())
    // The first click of the double-click quick-adds one item, then the dialog
    // rolls it back by decrementing the existing line.
    expect(storeMocks.addToOrder).toHaveBeenCalledTimes(1)
    expect(storeMocks.updateQuantity).toHaveBeenCalledWith('draft|1', 2)

    rerender(<ServeMenu canAddItems />)
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Add to order' })).toBeInTheDocument()
    })
    expect(screen.getByRole('spinbutton', { name: 'Quantity' })).toHaveValue(2)

    await user.type(screen.getByPlaceholderText('Notes for kitchen…'), 'No salt')
    await user.click(screen.getByRole('button', { name: 'Add to order' }))
    expect(storeMocks.updateQuantity).toHaveBeenLastCalledWith('draft|1', 2)
    expect(storeMocks.updateItemComment).toHaveBeenCalledWith('draft|1', 'No salt')
  })

  it('long-press opens the configurator without quick-add', async () => {
    vi.useFakeTimers()
    const { rerender } = render(<ServeMenu canAddItems />)
    const card = getCard()

    dispatchPointer(card, 'pointerdown', { x: 10, y: 10 })
    await act(async () => {
      vi.advanceTimersByTime(500)
    })

    expect(storeMocks.addToOrder).not.toHaveBeenCalled()
    expect(storeMocks.setSelectedItem).toHaveBeenCalledWith(
      expect.objectContaining({ item: 'ITEM-BIR' })
    )

    dispatchPointer(card, 'pointerup', { x: 10, y: 10 })
    fireEvent.click(card)
    expect(storeMocks.addToOrder).not.toHaveBeenCalled()

    vi.useRealTimers()
    rerender(<ServeMenu canAddItems />)
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Add to order' })).toBeInTheDocument()
    })
  })

  it('long-press cancelled by pointer move does not open configurator', async () => {
    vi.useFakeTimers()
    render(<ServeMenu canAddItems />)
    const card = getCard()

    dispatchPointer(card, 'pointerdown', { x: 10, y: 10 })
    dispatchPointer(card, 'pointermove', { x: 40, y: 10 })
    await act(async () => {
      vi.advanceTimersByTime(500)
    })
    dispatchPointer(card, 'pointerup', { x: 40, y: 10 })

    expect(storeMocks.setSelectedItem).not.toHaveBeenCalled()
    expect(storeMocks.addToOrder).not.toHaveBeenCalled()
  })

  it('Shift+Enter opens the configurator for keyboard users', async () => {
    const user = userEvent.setup()
    const { rerender } = render(<ServeMenu canAddItems />)

    getCard().focus()
    await user.keyboard('{Shift>}{Enter}{/Shift}')
    expect(storeMocks.setSelectedItem).toHaveBeenCalledWith(
      expect.objectContaining({ item: 'ITEM-BIR' })
    )
    expect(storeMocks.addToOrder).not.toHaveBeenCalled()

    rerender(<ServeMenu canAddItems />)
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Add to order' })).toBeInTheDocument()
    })
  })

  it('shows qty from activeOrders including loaded invoice rows', async () => {
    storeState.activeOrders = [
      {
        ...menuItem,
        quantity: 2,
        uniqueId: 'inv:row-1',
        invoiceItemName: 'row-1',
      },
      {
        ...menuItem,
        quantity: 1,
        uniqueId: 'draft|1',
      },
    ]
    render(<ServeMenu canAddItems canReduce canRemove />)

    await waitFor(() => {
      expect(screen.getByRole('group', { name: 'Chicken Biryani quantity 3' })).toBeInTheDocument()
    })
  })

  it('decrements draft lines without canReduce', async () => {
    const user = userEvent.setup()
    storeState.activeOrders = [
      {
        ...menuItem,
        quantity: 2,
        uniqueId: 'draft|1',
      },
    ]
    render(<ServeMenu canAddItems canReduce={false} canRemove={false} />)

    await user.click(screen.getByRole('button', { name: 'Decrease Chicken Biryani' }))
    expect(storeMocks.updateQuantity).toHaveBeenCalledWith('draft|1', 1)
  })

  it('blocks decrement of confirmed-only qty when canReduce is false', async () => {
    storeState.activeOrders = [
      {
        ...menuItem,
        quantity: 2,
        uniqueId: 'inv:row-1',
        invoiceItemName: 'row-1',
      },
    ]
    render(<ServeMenu canAddItems canReduce={false} canRemove={false} />)

    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Decrease Chicken Biryani' })).toBeDisabled()
    })
  })

  it('blocks remove of confirmed line when canRemove is false', async () => {
    storeState.activeOrders = [
      {
        ...menuItem,
        quantity: 1,
        uniqueId: 'inv:row-1',
        invoiceItemName: 'row-1',
      },
    ]
    render(<ServeMenu canAddItems canReduce canRemove={false} />)

    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Decrease Chicken Biryani' })).toBeDisabled()
    })
  })
})
