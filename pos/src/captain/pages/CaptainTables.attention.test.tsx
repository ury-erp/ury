import { act, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import CaptainTables from './CaptainTables';
import { ATTENTION_REFRESH_INTERVAL_MS } from '../../lib/table-attention';
import { call } from '@ury/core';

const getRoomsMock = vi.fn();
const getTablesMock = vi.fn();
const getActiveTableOrdersMock = vi.fn();
const getUserFullNamesMock = vi.fn();

vi.mock('../../lib/table-api', () => ({
  getRooms: (...args: any[]) => getRoomsMock(...args),
  getTables: (...args: any[]) => getTablesMock(...args),
  checkTableReservation: vi.fn().mockResolvedValue(null),
}));

vi.mock('../../lib/order-api', () => ({
  getTableOrder: vi.fn().mockResolvedValue({ message: null }),
}));

vi.mock('../lib/captain-table-api', () => ({
  getActiveTableOrders: (...args: any[]) => getActiveTableOrdersMock(...args),
  getUserFullNames: (...args: any[]) => getUserFullNamesMock(...args),
}));

// The context shim carries the hard-coded `tableAttention: 0` placeholder
// (see useCaptainContext.ts) — the page must read the REAL cached POS Profile
// from the store instead. Keeping 0 here makes the tests prove that.
const captainContextMock = {
  context: { user: 'captain1', roles: ['Waiter'], branch: 'Kozhikode', rooms: [] },
  user: { name: 'captain1', roles: ['Waiter'] },
  roles: ['Waiter'],
  branch: 'Kozhikode',
  rooms: [],
  posProfile: { tableAttention: 0 },
  capabilities: { canAccessOtherCaptainsTables: false },
  openingState: null,
  isLoading: false,
  error: null,
  refetch: vi.fn(),
};

vi.mock('../hooks/useCaptainContext', () => ({
  useCaptainContext: () => captainContextMock,
}));

const mockPosStore = {
  posProfile: {
    name: 'POS-001',
    branch: 'Kozhikode',
    tableAttention: 30,
  },
};

vi.mock('../../store/pos-store', () => ({
  usePOSStore: (selector: (state: { posProfile: unknown }) => unknown) =>
    selector({ posProfile: mockPosStore.posProfile }),
}));

vi.mock('react-router-dom', () => ({
  useNavigate: () => vi.fn(),
}));

vi.mock('@ury/core', async (importOriginal) => {
  const actual = await importOriginal<Record<string, unknown>>();
  return {
    ...actual,
    subscribeTableOccupancy: vi.fn(() => vi.fn()),
    call: { get: vi.fn() },
  };
});

vi.mock('@ury/ui', () => ({
  Spinner: () => <div data-testid="spinner">Loading...</div>,
  Button: ({ children, onClick, ...props }: any) => (
    <button onClick={onClick} {...props}>
      {children}
    </button>
  ),
  Badge: ({ children }: any) => <span>{children}</span>,
  showToast: { success: vi.fn(), error: vi.fn() },
  cn: (...args: any[]) => args.filter(Boolean).join(' '),
}));

const MIN = 60_000;

/** Bare "HH:MM:SS" Frappe Time string for `minutes` minutes before the mocked clock. */
function minutesAgo(minutes: number): string {
  const d = new Date(Date.now() - minutes * MIN);
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

/** Local ISO string (no microseconds), matching get_server_time's payload shape. */
function serverIsoNow(): string {
  const d = new Date();
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

function table(overrides: Record<string, unknown>) {
  return {
    name: 'T1',
    occupied: 0,
    disabled: 0,
    restaurant_room: 'Main Hall',
    latest_invoice_time: null,
    table_shape: 'Rectangle',
    is_take_away: 0,
    no_of_seats: 4,
    ...overrides,
  };
}

function cardOf(tableName: string): HTMLElement {
  return screen.getByText(tableName).closest('button')!;
}

async function flushAsync() {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(0);
  });
}

async function renderCaptainTables() {
  let utils: ReturnType<typeof render> | undefined;
  await act(async () => {
    utils = render(<CaptainTables />);
  });
  // Rooms fetch -> rooms effect -> tables fetch: two chained async stages.
  await flushAsync();
  await flushAsync();
  return utils!;
}

function setVisibility(state: 'visible' | 'hidden') {
  Object.defineProperty(document, 'visibilityState', { value: state, configurable: true });
}

describe('CaptainTables — attention badge plumbing', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date(2026, 11, 1, 12, 0, 0));
    setVisibility('visible');
    vi.clearAllMocks();
    mockPosStore.posProfile.tableAttention = 30;
    vi.mocked(call.get).mockImplementation(() =>
      Promise.resolve({ message: serverIsoNow() })
    );
    getRoomsMock.mockResolvedValue([{ name: 'Main Hall', branch: 'Kozhikode' }]);
    getActiveTableOrdersMock.mockResolvedValue(new Map());
    getUserFullNamesMock.mockResolvedValue(new Map());
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('badges occupied tables past the cached-profile threshold, not the context shim', async () => {
    getTablesMock.mockResolvedValue([
      table({ name: 'T-stale', occupied: 1, latest_invoice_time: minutesAgo(45) }),
      table({ name: 'T-fresh', occupied: 1, latest_invoice_time: minutesAgo(10) }),
      table({ name: 'T-free', occupied: 0, latest_invoice_time: minutesAgo(120) }),
    ]);

    await renderCaptainTables();

    expect(
      within(cardOf('T-stale')).getByRole('img', { name: 'Needs attention' })
    ).toHaveAttribute('title', 'Occupied for 30 minutes or more — needs attention');
    expect(
      within(cardOf('T-fresh')).queryByRole('img', { name: 'Needs attention' })
    ).toBeNull();
    expect(
      within(cardOf('T-free')).queryByRole('img', { name: 'Needs attention' })
    ).toBeNull();
  });

  it('keeps disabled filtering intact while badging disabled occupied tables', async () => {
    getTablesMock.mockResolvedValue([
      table({ name: 'T-disabled-free', occupied: 0, disabled: 1, latest_invoice_time: minutesAgo(120) }),
      table({ name: 'T-disabled-occupied', occupied: 1, disabled: 1, latest_invoice_time: minutesAgo(45) }),
    ]);

    await renderCaptainTables();

    // Disabled free table is hidden entirely (disabled filtering preserved)…
    expect(screen.queryByText('T-disabled-free')).not.toBeInTheDocument();
    // …while a disabled occupied table stays reachable AND gets its badge.
    expect(
      within(cardOf('T-disabled-occupied')).getByRole('img', { name: 'Needs attention' })
    ).toBeInTheDocument();
  });

  it('shows no badges when the cached profile threshold is zero or missing', async () => {
    mockPosStore.posProfile.tableAttention = 0;
    getTablesMock.mockResolvedValue([
      table({ name: 'T-stale', occupied: 1, latest_invoice_time: minutesAgo(45) }),
    ]);

    await renderCaptainTables();
    expect(screen.queryByRole('img', { name: 'Needs attention' })).not.toBeInTheDocument();

    mockPosStore.posProfile.tableAttention = undefined as never;
    getTablesMock.mockResolvedValue([
      table({ name: 'T-stale', occupied: 1, latest_invoice_time: minutesAgo(45) }),
    ]);

    await renderCaptainTables();
    expect(screen.queryByRole('img', { name: 'Needs attention' })).not.toBeInTheDocument();
  });

  it('lights up automatically when the threshold is crossed between refreshes', async () => {
    getTablesMock.mockResolvedValue([
      table({ name: 'T-cross', occupied: 1, latest_invoice_time: minutesAgo(29) }),
    ]);

    await renderCaptainTables();
    expect(screen.queryByRole('img', { name: 'Needs attention' })).not.toBeInTheDocument();

    await act(async () => {
      vi.setSystemTime(new Date(2026, 11, 1, 12, 2, 0)); // 31 min elapsed now
      await vi.advanceTimersByTimeAsync(2 * MIN);
    });

    expect(screen.getByRole('img', { name: 'Needs attention' })).toBeInTheDocument();
  });

  it('updates immediately when the tab becomes visible again, without waiting for the tick', async () => {
    getTablesMock.mockResolvedValue([
      table({ name: 'T-cross', occupied: 1, latest_invoice_time: minutesAgo(29) }),
    ]);

    await renderCaptainTables();
    expect(screen.queryByRole('img', { name: 'Needs attention' })).not.toBeInTheDocument();

    // No interval tick: only the visibility resume may move the clock here.
    await act(async () => {
      vi.setSystemTime(new Date(2026, 11, 1, 12, 2, 0)); // 31 min elapsed now
      document.dispatchEvent(new Event('visibilitychange'));
    });

    expect(screen.getByRole('img', { name: 'Needs attention' })).toBeInTheDocument();
  });

  it('fetches the server-time offset exactly once across ticks', async () => {
    getTablesMock.mockResolvedValue([
      table({ name: 'T-stale', occupied: 1, latest_invoice_time: minutesAgo(45) }),
    ]);

    await renderCaptainTables();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(ATTENTION_REFRESH_INTERVAL_MS * 3);
    });

    expect(vi.mocked(call.get)).toHaveBeenCalledTimes(1);
    expect(vi.mocked(call.get).mock.calls[0][0]).toBe(
      'ury.ury.api.ury_server_time.get_server_time'
    );
  });

  it('falls back to the device clock when the server-time fetch fails', async () => {
    vi.mocked(call.get).mockRejectedValue(new Error('network down'));
    getTablesMock.mockResolvedValue([
      table({ name: 'T-stale', occupied: 1, latest_invoice_time: minutesAgo(45) }),
    ]);

    await renderCaptainTables();

    expect(screen.getByRole('img', { name: 'Needs attention' })).toBeInTheDocument();
  });

  it('cleans up the attention clock on unmount', async () => {
    const clearIntervalSpy = vi.spyOn(window, 'clearInterval');
    const removeSpy = vi.spyOn(document, 'removeEventListener');
    getTablesMock.mockResolvedValue([
      table({ name: 'T-stale', occupied: 1, latest_invoice_time: minutesAgo(45) }),
    ]);

    const utils = await renderCaptainTables();
    expect(screen.getByRole('img', { name: 'Needs attention' })).toBeInTheDocument();

    clearIntervalSpy.mockClear();
    removeSpy.mockClear();

    await act(async () => {
      utils.unmount();
    });

    expect(clearIntervalSpy).toHaveBeenCalledTimes(1);
    expect(
      removeSpy.mock.calls.filter(([type]) => type === 'visibilitychange')
    ).toHaveLength(2);
  });
});
