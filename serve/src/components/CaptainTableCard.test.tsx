import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import CaptainTableCard from './CaptainTableCard'
import type { Table } from '../lib/table-api'

vi.mock('@ury/core', () => ({
  formatCurrency: (n: number) => `₹${n}`,
}))

const table: Table = {
  name: 'T12',
  occupied: 1,
  latest_invoice_time: new Date(Date.now() - 5 * 60_000).toISOString(),
  is_take_away: 0,
  restaurant_room: 'Hall A',
  table_shape: 'Square',
  no_of_seats: 4,
}

const freeTable: Table = {
  ...table,
  name: 'T1',
  occupied: 0,
  latest_invoice_time: null,
}

describe('CaptainTableCard', () => {
  it('renders a large touch target with readable table identity', () => {
    render(
      <CaptainTableCard
        table={table}
        ownership="mine"
        order={{
          invoiceName: 'INV',
          waiter: 'captain1',
          grandTotal: 250,
          invoicePrinted: false,
        }}
        onTap={() => undefined}
      />
    )

    const card = screen.getByRole('button', { name: /T12/i })
    expect(card.className).toMatch(/min-h-\[11\.5rem\]/)
    expect(screen.getByText('T12').className).toMatch(/text-lg/)
    expect(screen.getByText('4')).toBeInTheDocument()
  })

  it('keeps a long table name fully visible outside the badge and print-error row', () => {
    render(
      <CaptainTableCard
        table={{
          ...table,
          name: 'Takeaway Counter 12',
          latest_invoice_time: new Date(Date.now() - 30 * 60_000).toISOString(),
        }}
        ownership="mine"
        order={{
          invoiceName: 'INV',
          waiter: 'captain1',
          grandTotal: 250,
          invoicePrinted: false,
        }}
        onTap={() => undefined}
        attentionThresholdMinutes={15}
        printError="Printer offline"
        onShowPrintError={() => undefined}
        menuOpen
        onMenuOpenChange={() => undefined}
        onMerge={() => undefined}
      />
    )

    const name = screen.getByText('Takeaway Counter 12')
    expect(name.className).not.toMatch(/truncate/)
    expect(name.className).toMatch(/break-words/)

    const nameRow = name.parentElement as HTMLElement
    expect(nameRow.contains(screen.getByRole('img', { name: /Needs attention/i }))).toBe(false)
    expect(
      nameRow.contains(screen.getByRole('button', { name: 'Bill print failed. Show error' }))
    ).toBe(false)
  })

  it('shows merge partners and owner for other-captain occupancy', () => {
    render(
      <CaptainTableCard
        table={table}
        ownership="other"
        ownerName="Sam Waiter"
        mergePartners={['T13']}
        order={{
          invoiceName: 'INV',
          waiter: 'sam',
          grandTotal: 90,
          invoicePrinted: false,
        }}
        onTap={() => undefined}
      />
    )

    expect(screen.getByText('+ T13')).toBeInTheDocument()
    expect(screen.getByText('Sam Waiter')).toBeInTheDocument()
  })

  it('keeps the same height classes for free and occupied cards', () => {
    const { rerender } = render(
      <CaptainTableCard table={freeTable} ownership="free" onTap={() => undefined} />
    )
    const freeCard = screen.getByRole('button', { name: /T1/i })
    expect(freeCard.className).toMatch(/min-h-\[11\.5rem\]/)
    expect(freeCard.querySelector('.invisible')).not.toBeNull()

    rerender(
      <CaptainTableCard
        table={table}
        ownership="mine"
        order={{
          invoiceName: 'INV',
          waiter: 'captain1',
          grandTotal: 250,
          invoicePrinted: false,
        }}
        onTap={() => undefined}
      />
    )
    const occupiedCard = screen.getByRole('button', { name: /T12/i })
    expect(occupiedCard.className).toMatch(/min-h-\[11\.5rem\]/)
  })

  it('exposes transfer actions in the menu for an occupied table', async () => {
    const user = userEvent.setup()
    const onTransferTable = vi.fn()
    const onTransferCaptain = vi.fn()
    const onMenuOpenChange = vi.fn()

    render(
      <CaptainTableCard
        table={table}
        ownership="mine"
        order={{
          invoiceName: 'INV',
          waiter: 'captain1',
          grandTotal: 250,
          invoicePrinted: false,
        }}
        onTap={() => undefined}
        menuOpen
        onMenuOpenChange={onMenuOpenChange}
        onMerge={() => undefined}
        onTransferTable={onTransferTable}
        onTransferCaptain={onTransferCaptain}
        showCaptainTransfer
      />
    )

    expect(screen.getByRole('button', { name: 'Transfer table' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Transfer captain' })).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Transfer table' }))
    expect(onTransferTable).toHaveBeenCalled()
  })

  it('hides captain transfer without the capability', () => {
    render(
      <CaptainTableCard
        table={table}
        ownership="mine"
        order={{
          invoiceName: 'INV',
          waiter: 'captain1',
          grandTotal: 250,
          invoicePrinted: false,
        }}
        onTap={() => undefined}
        menuOpen
        onMenuOpenChange={() => undefined}
        onMerge={() => undefined}
        onTransferTable={() => undefined}
        onTransferCaptain={() => undefined}
        showCaptainTransfer={false}
      />
    )

    expect(screen.getByRole('button', { name: 'Transfer table' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Transfer captain' })).not.toBeInTheDocument()
  })
})

describe('CaptainTableCard attention badge', () => {
  /** Fixed local wall-clock anchor: 2026-12-01 12:00:00 in the running timezone. */
  const NOW = new Date(2026, 11, 1, 12, 0, 0).getTime()

  const occupiedTable = (latestInvoiceTime: string | null): Table => ({
    name: 'T12',
    occupied: 1,
    latest_invoice_time: latestInvoiceTime,
    is_take_away: 0,
    restaurant_room: 'Hall A',
    table_shape: 'Square',
    no_of_seats: 4,
  })

  const renderCard = (props: {
    table: Table
    attentionThresholdMinutes?: number | null
    invoicePrinted?: boolean
  }) =>
    render(
      <CaptainTableCard
        table={props.table}
        ownership="mine"
        order={{
          invoiceName: 'INV',
          waiter: 'captain1',
          grandTotal: 250,
          invoicePrinted: props.invoicePrinted ?? false,
        }}
        onTap={() => undefined}
        attentionThresholdMinutes={props.attentionThresholdMinutes}
        serverNowMs={NOW}
      />
    )

  it('shows the badge when an occupied table is open longer than the threshold', () => {
    renderCard({ table: occupiedTable('11:30:00'), attentionThresholdMinutes: 15 })

    const badge = screen.getByRole('img', { name: 'Needs attention — open 30m' })
    expect(badge).toBeInTheDocument()
    expect(badge.className).toMatch(/rounded-full/)
    expect(badge.className).toMatch(/bg-red-600/)
    expect(badge.className).toMatch(/text-white/)
    expect(badge.textContent).toBe('!')
  })

  it('shows the badge at exactly the threshold', () => {
    renderCard({ table: occupiedTable('11:45:00'), attentionThresholdMinutes: 15 })

    expect(screen.getByRole('img', { name: 'Needs attention — open 15m' })).toBeInTheDocument()
  })

  it('hides the badge while the table is under the threshold', () => {
    renderCard({ table: occupiedTable('11:50:00'), attentionThresholdMinutes: 15 })

    expect(screen.queryByRole('img', { name: /Needs attention/i })).not.toBeInTheDocument()
  })

  it('hides the badge without a positive threshold', () => {
    for (const attentionThresholdMinutes of [null, 0, undefined]) {
      const { unmount } = renderCard({
        table: occupiedTable('10:00:00'),
        attentionThresholdMinutes,
      })
      expect(screen.queryByRole('img', { name: /Needs attention/i })).not.toBeInTheDocument()
      unmount()
    }
  })

  it('hides the badge when the table time is missing or unparseable', () => {
    for (const latestInvoiceTime of [null, '']) {
      const { unmount } = renderCard({ table: occupiedTable(latestInvoiceTime), attentionThresholdMinutes: 15 })
      expect(screen.queryByRole('img', { name: /Needs attention/i })).not.toBeInTheDocument()
      unmount()
    }
  })

  it('never flags free tables, even with an old invoice time', () => {
    renderCard({
      table: { ...occupiedTable('09:00:00'), occupied: 0 },
      attentionThresholdMinutes: 15,
    })

    expect(screen.queryByRole('img', { name: /Needs attention/i })).not.toBeInTheDocument()
  })

  it('still flags billed tables past the threshold (no billed-status exclusion)', () => {
    renderCard({ table: occupiedTable('11:30:00'), attentionThresholdMinutes: 15, invoicePrinted: true })

    expect(screen.getByRole('img', { name: 'Needs attention — open 30m' })).toBeInTheDocument()
  })

  it('does not recolor the card when the badge shows', () => {
    renderCard({ table: occupiedTable('11:30:00'), attentionThresholdMinutes: 15 })

    const card = screen.getByRole('button', { name: /T12/i })
    expect(card.className).toMatch(/bg-sky-50/)
    expect(card.className).not.toMatch(/bg-red-600/)
  })
})
