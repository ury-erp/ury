import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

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

import ServeMenu from '../components/ServeMenu'
import { useServeStore, type MenuItem } from '../store/serve-store'

const menuItem: MenuItem = {
  id: 'ITEM-BIR',
  item: 'ITEM-BIR',
  item_name: 'Chicken Biryani',
  name: 'Chicken Biryani',
  price: 250,
  image: null,
  course: 'Main',
  course_label: 'Main',
  special_dish: 0,
} as MenuItem

function stepperGroup() {
  return screen.queryByRole('group', { name: /Chicken Biryani quantity \d+/ })
}

function stepperQty(): number | null {
  const group = stepperGroup()
  if (!group) return null
  const match = /quantity (\d+)/.exec(group.getAttribute('aria-label') ?? '')
  return match ? Number(match[1]) : null
}

describe('cart -> menu quantity sync (real zustand store + ServeMenu)', () => {
  beforeEach(() => {
    useServeStore.setState({
      menuItems: [menuItem],
      menuLoading: false,
      categories: [{ name: 'Main', label: 'Main' }],
      selectedCategory: '',
      searchQuery: '',
      quickFilter: 'all',
      // No posProfile.name, so the real fetchMenuItems is a no-op.
      posProfile: { show_image: 0, branch: 'BR', company: 'CO' } as never,
      activeOrders: [],
      selectedItem: null,
    } as never)
  })

  it('(a) unsent line qty change in store is reflected on the card without remount', async () => {
    const store = useServeStore.getState()
    await store.addToOrder({ ...menuItem, quantity: 2 })
    const uniqueId = useServeStore.getState().activeOrders[0].uniqueId

    const { rerender } = render(<ServeMenu canAddItems canReduce canRemove />)
    expect(stepperQty()).toBe(2)

    await act(async () => {
      await useServeStore.getState().updateQuantity(uniqueId!, 1)
    })
    expect(stepperQty()).toBe(1)

    // Same mounted tree: no remount happened between the two reads.
    rerender(<ServeMenu canAddItems canReduce canRemove />)
    expect(stepperQty()).toBe(1)

    await act(async () => {
      await useServeStore.getState().removeFromOrder(uniqueId!)
    })
    expect(stepperGroup()).toBeNull()
  })

  it('(b) confirmed line plus unsent line of same item: unsent change shows summed qty', async () => {
    useServeStore.setState({
      activeOrders: [
        {
          ...menuItem,
          quantity: 2,
          uniqueId: 'inv:row-1',
          invoiceItemName: 'row-1',
          reservationLineKey: 'RES-KEY-1',
        },
      ],
    } as never)
    await useServeStore.getState().addToOrder({ ...menuItem, quantity: 1 })
    const draft = useServeStore.getState().activeOrders.find((r) => !r.invoiceItemName)!
    expect(draft.uniqueId).not.toBe('RES-KEY-1')

    render(<ServeMenu canAddItems canReduce canRemove />)
    expect(stepperQty()).toBe(3)

    await act(async () => {
      await useServeStore.getState().updateQuantity(draft.uniqueId!, 4)
    })
    expect(stepperQty()).toBe(6)

    await act(async () => {
      await useServeStore.getState().updateQuantity(draft.uniqueId!, 1)
    })
    expect(stepperQty()).toBe(3)
  })
})

// ---- (c) Order page on a phone: cart +/- then Menu toggle --------------------
// Reuses the Order.flow.test.tsx mocking approach for route, table/captain
// context and root store. ServeMenu and serve-store stay real so the card qty
// comes from the same zustand state the cart writes to.

const orderPageState = vi.hoisted(() => ({
  table: 'T-101',
  permissions: {
    view: true,
    modify: true,
    reduce_items: true,
    remove_items: true,
    transfer_table: false,
    transfer_captain: false,
    print_bill: false,
    reprint_kot: false,
    settle: false,
    cancel: false,
  },
}))

// Network-backed lookups Order.tsx fires on mount; stubbed so the test stays offline.
vi.mock('../lib/table-api', () => ({ getVacantTablesForBranch: vi.fn().mockResolvedValue([]) }))
vi.mock('../lib/captain-table-api', () => ({ getBranchCaptains: vi.fn().mockResolvedValue([]) }))
vi.mock('../lib/serve-extras-api', () => ({ getCustomerFavouriteItems: vi.fn().mockResolvedValue([]) }))
vi.mock('../lib/cancel-api', () => ({ canCancelOrder: vi.fn().mockResolvedValue(false), cancelOrder: vi.fn() }))
vi.mock('../lib/captain-context-api', () => ({ getCaptainContext: vi.fn() }))
vi.mock('../lib/customer-api', () => ({ addCustomer: vi.fn(), searchCustomers: vi.fn().mockResolvedValue([]) }))
vi.mock('../lib/print', () => ({ printOrder: vi.fn() }))
vi.mock('../lib/invoice-api', () => ({ resolvePrintFormat: vi.fn() }))

vi.mock('react-router-dom', () => ({
  useNavigate: () => vi.fn(),
  useParams: () => ({ table: orderPageState.table }),
  useLocation: () => ({ pathname: `/table/${orderPageState.table}` }),
}))

vi.mock('../hooks/useCaptainContext', () => ({
  useCaptainContext: () => ({
    capabilities: { canSettlePayment: false, canTakeawayOrder: false },
    context: { pos_profile: { remove_items: true } },
  }),
}))

vi.mock('../hooks/useTableOrderContext', async () => {
  const { useServeStore: useServeStoreForCart } = await import('../store/serve-store')
  return {
  useTableOrderContext: () => ({
    context: {
      table: { name: orderPageState.table, restaurant_room: 'Hall A' },
      order: { name: 'ORD-1', items: [], waiter: 'captain1', status: 'Open', invoice_printed: 0 },
      assignment: { waiter: 'captain1', is_mine: true },
      permissions: orderPageState.permissions,
    },
    permissions: orderPageState.permissions,
    isContextLoading: false,
    isContextRefreshing: false,
    contextError: null,
    isOrderReady: true,
    alreadyOrderedLines: [],
    // Stand-in for the real hook's diff: unsent store lines become delta rows
    // with curQty = store quantity, so Order.tsx cart +/- writes the store.
    newOrChangedLines: useServeStoreForCart
      .getState()
      .activeOrders.filter((row) => !row.invoiceItemName)
      .map((row) => ({
        ...row,
        baseQty: 0,
        curQty: row.quantity,
        delta: row.quantity,
      })),
    reductionPendingLines: [],
    refetchContext: vi.fn().mockResolvedValue(undefined),
    refreshContext: vi.fn().mockResolvedValue(null),
  }),
  }
})

vi.mock('../store/root-store', () => ({
  useRootStore: (selector: (s: { user: { name: string } }) => unknown) =>
    selector({ user: { name: 'captain1' } }),
}))

import OrderPage from './Order'

describe('Order page (phone) cart -> menu qty sync', () => {
  beforeEach(() => {
    orderPageState.table = 'T-101'
    useServeStore.setState({
      menuItems: [menuItem],
      categories: [{ name: 'Main', label: 'Main' }],
      selectedCategory: '',
      searchQuery: '',
      quickFilter: 'all',
      posProfile: { name: undefined, show_image: 0, branch: 'BR', company: 'CO', print_format: 'Standard' } as never,
      selectedRoom: 'Hall A',
      selectedOrderType: 'Dine In',
      activeOrders: [],
      draftTable: 'T-101',
    } as never)
  })

  it('(c) cart +/- on mobile is reflected on the menu card after switching to Menu', async () => {
    await useServeStore.getState().addToOrder({ ...menuItem, quantity: 2 })
    const draftId = useServeStore.getState().activeOrders[0].uniqueId

    const { container } = render(<OrderPage />)
    // Phone-only regions: the Menu/Order toggle pill and the menu-or-cart body.
    const toggle = container.querySelector('.lg\\:hidden') as HTMLElement
    const mobile = container.querySelector('.min-h-0.flex-1.flex-col.lg\\:hidden') as HTMLElement
    expect(toggle).not.toBeNull()
    expect(mobile).not.toBeNull()

    const user = userEvent.setup()
    // A new-order table opens on the menu; switch the phone toggle to the cart.
    await user.click(within(toggle).getByRole('button', { name: /^Order$/ }))
    const increase = () => within(mobile).getByRole('button', { name: 'Increase' })
    const decrease = () => within(mobile).getByRole('button', { name: 'Decrease' })

    await user.click(increase())
    expect(useServeStore.getState().activeOrders.find((r) => r.uniqueId === draftId)?.quantity).toBe(3)

    await user.click(decrease())
    await user.click(decrease())
    expect(useServeStore.getState().activeOrders.find((r) => r.uniqueId === draftId)?.quantity).toBe(1)

    await user.click(within(toggle).getByRole('button', { name: /^Menu$/ }))
    const card = within(mobile).getByRole('group', { name: /Chicken Biryani quantity \d+/ })
    expect(card).toHaveAccessibleName('Chicken Biryani quantity 1')
  })
})
