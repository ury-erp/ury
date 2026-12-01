import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import CaptainTableCard from './CaptainTableCard';

vi.mock('@ury/ui', () => ({
  cn: (...args: any[]) => args.filter(Boolean).join(' '),
  Badge: ({ children }: any) => <span>{children}</span>,
}));

vi.mock('@ury/core', () => ({
  formatCurrency: (amount: number) => `Rs. ${amount}`,
}));

const MIN = 60_000;
const NOW_MS = new Date(2026, 11, 1, 12, 0, 0).getTime();

const occupiedTable = {
  name: 'T1',
  occupied: 1,
  latest_invoice_time: '11:15:00', // 45m before NOW_MS
  is_take_away: 0,
  restaurant_room: 'Main',
  table_shape: 'Rectangle',
  no_of_seats: 4,
};

function renderCard(cardProps: Record<string, unknown> = {}, tableOverrides: Record<string, unknown> = {}) {
  return render(
    <CaptainTableCard
      table={{ ...occupiedTable, ...tableOverrides } as any}
      ownership="mine"
      onTap={() => {}}
      nowMs={NOW_MS}
      {...cardProps}
    />
  );
}

describe('CaptainTableCard — attention badge', () => {
  it('shows the badge for occupied tables over or exactly at the threshold', () => {
    const { unmount } = renderCard({ attentionThresholdMinutes: 30 });
    expect(screen.getByRole('img', { name: 'Needs attention' })).toBeInTheDocument();
    unmount();

    renderCard({ attentionThresholdMinutes: 45 }); // exactly 45m elapsed
    expect(screen.getByRole('img', { name: 'Needs attention' })).toHaveAttribute(
      'title',
      'Occupied for 45 minutes or more — needs attention'
    );
  });

  it('hides the badge under the threshold, for free tables, and without a timestamp', () => {
    const { unmount } = renderCard({ attentionThresholdMinutes: 60 });
    expect(screen.queryByRole('img', { name: 'Needs attention' })).toBeNull();
    unmount();

    const { unmount: unmount2 } = renderCard({ attentionThresholdMinutes: 30 }, { occupied: 0 });
    expect(screen.queryByRole('img', { name: 'Needs attention' })).toBeNull();
    unmount2();

    renderCard({ attentionThresholdMinutes: 30 }, { latest_invoice_time: null });
    expect(screen.queryByRole('img', { name: 'Needs attention' })).toBeNull();
  });

  it('hides the badge when the threshold config is zero or missing', () => {
    const { unmount } = renderCard({ attentionThresholdMinutes: 0 });
    expect(screen.queryByRole('img', { name: 'Needs attention' })).toBeNull();
    unmount();

    renderCard({});
    expect(screen.queryByRole('img', { name: 'Needs attention' })).toBeNull();
  });

  it('still badges a billed-but-occupied table (no billed exclusion)', () => {
    render(
      <CaptainTableCard
        table={occupiedTable as any}
        order={{ invoiceName: 'INV-001', waiter: 'w1', grandTotal: 500, invoicePrinted: true }}
        ownership="other"
        onTap={() => {}}
        attentionThresholdMinutes={30}
        nowMs={NOW_MS}
      />
    );
    expect(screen.getByRole('img', { name: 'Needs attention' })).toBeInTheDocument();
  });

  it('crosses the threshold on re-render as nowMs advances', () => {
    const { rerender } = render(
      <CaptainTableCard
        table={{ ...occupiedTable, latest_invoice_time: '11:40:00' } as any} // 20m at NOW_MS
        ownership="mine"
        onTap={() => {}}
        attentionThresholdMinutes={30}
        nowMs={NOW_MS}
      />
    );
    expect(screen.queryByRole('img', { name: 'Needs attention' })).toBeNull();

    rerender(
      <CaptainTableCard
        table={{ ...occupiedTable, latest_invoice_time: '11:40:00' } as any} // 50m later
        ownership="mine"
        onTap={() => {}}
        attentionThresholdMinutes={30}
        nowMs={NOW_MS + 30 * MIN}
      />
    );
    expect(screen.getByRole('img', { name: 'Needs attention' })).toBeInTheDocument();
  });

  it('follows occupied/free transitions on re-render', () => {
    const { rerender } = render(
      <CaptainTableCard
        table={occupiedTable as any}
        ownership="mine"
        onTap={() => {}}
        attentionThresholdMinutes={30}
        nowMs={NOW_MS}
      />
    );
    expect(screen.getByRole('img', { name: 'Needs attention' })).toBeInTheDocument();

    rerender(
      <CaptainTableCard
        table={{ ...occupiedTable, occupied: 0 } as any}
        ownership="free"
        onTap={() => {}}
        attentionThresholdMinutes={30}
        nowMs={NOW_MS}
      />
    );
    expect(screen.queryByRole('img', { name: 'Needs attention' })).toBeNull();
  });

  it('anchors the badge math to the server offset when nowMs is omitted', () => {
    vi.useFakeTimers();
    vi.setSystemTime(NOW_MS);
    try {
      // Device clock says 12:00, but the server is 40m ahead: a table opened
      // at 12:20 site time has been open 20 site-minutes even though the bare
      // time (12:20) is still in the device's future — device-clock math alone
      // can never badge it.
      render(
        <CaptainTableCard
          table={{ ...occupiedTable, latest_invoice_time: '12:20:00' } as any}
          ownership="mine"
          onTap={() => {}}
          attentionThresholdMinutes={20}
          serverTimeOffsetMs={40 * MIN}
        />
      );
      expect(screen.getByRole('img', { name: 'Needs attention' })).toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });

  it('labels elapsed time from the bare HH:MM:SS invoice time', () => {
    const cases: Array<[string, string]> = [
      ['11:59:45', 'just now'],
      ['11:30:00', '30m'],
      ['10:30:00', '1h 30m'],
      ['9:00:00', '3h'],
    ];
    for (const [latestInvoiceTime, label] of cases) {
      const { unmount } = renderCard(
        { attentionThresholdMinutes: null },
        { latest_invoice_time: latestInvoiceTime }
      );
      expect(screen.getByText(label)).toBeInTheDocument();
      unmount();
    }
  });

  it('renders no elapsed row for free tables', () => {
    renderCard({ attentionThresholdMinutes: null }, { occupied: 0, latest_invoice_time: '11:15:00' });
    expect(screen.queryByText('45m')).toBeNull();
  });
});
