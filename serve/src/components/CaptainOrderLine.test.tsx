import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import CaptainOrderLine from './CaptainOrderLine'
import type { OrderDeltaLine } from '../hooks/useTableOrderContext'

vi.mock('@ury/core', () => ({
  formatCurrency: (n: number) => `₹${n}`,
}))

const newLine: OrderDeltaLine = {
  uniqueId: 'draft|1',
  id: 'ITEM-1',
  name: 'Soup',
  price: 120,
  baseQty: 0,
  curQty: 1,
  delta: 1,
  confirmedQty: 0,
}

const sentLine: OrderDeltaLine = {
  uniqueId: 'confirmed|1',
  id: 'ITEM-1',
  name: 'Soup',
  price: 120,
  baseQty: 2,
  curQty: 2,
  delta: 0,
  confirmedQty: 2,
}

describe('CaptainOrderLine remove control', () => {
  it('delta row renders the Remove item button and calls onRemove', async () => {
    const user = userEvent.setup()
    const onRemove = vi.fn()
    render(
      <CaptainOrderLine
        line={{ ...newLine, baseQty: 2, curQty: 4, delta: 2, confirmedQty: 2 }}
        variant="delta"
        onIncrement={vi.fn()}
        onDecrement={vi.fn()}
        onRemove={onRemove}
      />
    )

    const trash = screen.getByRole('button', { name: 'Remove item' })
    expect(trash).not.toBeDisabled()
    expect(trash).toHaveClass('w-9', 'h-9', 'rounded-full', 'border-red-200', 'text-red-600')
    await user.click(trash)
    expect(onRemove).toHaveBeenCalledTimes(1)
  })

  it('delta row keeps minus, plus and trash together', () => {
    render(
      <CaptainOrderLine
        line={newLine}
        variant="delta"
        onIncrement={vi.fn()}
        onDecrement={vi.fn()}
        onRemove={vi.fn()}
      />
    )

    expect(screen.getByRole('button', { name: 'Decrease' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Increase' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Remove item' })).toBeInTheDocument()
  })

  it('delta trash is disabled when the row is disabled', () => {
    render(
      <CaptainOrderLine line={newLine} variant="delta" disabled onRemove={vi.fn()} />
    )

    expect(screen.getByRole('button', { name: 'Remove item' })).toBeDisabled()
  })

  it('delta row hides trash when no onRemove is passed', () => {
    render(<CaptainOrderLine line={newLine} variant="delta" onIncrement={vi.fn()} />)

    expect(screen.queryByRole('button', { name: 'Remove item' })).not.toBeInTheDocument()
  })

  it('confirmed row trash calls onRemove', async () => {
    const user = userEvent.setup()
    const onRemove = vi.fn()
    render(
      <CaptainOrderLine
        line={sentLine}
        variant="confirmed"
        onDecrement={vi.fn()}
        onIncrement={vi.fn()}
        onRemove={onRemove}
      />
    )

    await user.click(screen.getByRole('button', { name: 'Remove item' }))
    expect(onRemove).toHaveBeenCalledTimes(1)
  })

  it('reduction row never shows the trash control', () => {
    render(
      <CaptainOrderLine
        line={{ ...sentLine, delta: -1, confirmedQty: 2, curQty: 1 }}
        variant="reduction"
        onRemove={vi.fn()}
        onRestore={vi.fn()}
      />
    )

    expect(screen.queryByRole('button', { name: 'Remove item' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Undo reduction' })).toBeInTheDocument()
  })
})
