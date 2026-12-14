import { act, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import TableView from './Table';
import { ATTENTION_REFRESH_INTERVAL_MS } from '../lib/table-attention';
import { call } from '@ury/core';

const getRoomsMock = vi.fn();
const getTablesMock = vi.fn();
const getTableCountMock = vi.fn();

vi.mock('../lib/table-api', () => ({
  getRooms: (...args: any[]) => getRoomsMock(...args),
  getTables: (...args: any[]) => getTablesMock(...args),
  getTableCount: (...args: any[]) => getTableCountMock(...args),
  getVacantTablesForBranch: vi.fn().mockResolvedValue([]),
  mergeTablesBatch: vi.fn().mockResolvedValue(undefined),
  unmergeTables: vi.fn().mockResolvedValue(undefined),
}));

vi.mock('../lib/order-api', () => ({
  getTableOrder: vi.fn().mockResolvedValue({ message: null }),
  captainTransfer: vi.fn().mockResolvedValue(undefined),
  tableTransfer: vi.fn().mockResolvedValue(undefined),
}));

vi.mock('../lib/print', () => ({
  printOrder: vi.fn().mockResolvedValue(undefined),
}));

vi.mock('../lib/invoice-api', () => ({
  resolvePrintFormat: vi.fn(() => 'Thermal'),
}));

const mockPosStore = {
  posProfile: {
    name: 'POS-001',
    branch: 'Kozhikode',
    print_format: 'Thermal',
    tableAttention: 30,
  },
  setSelectedTable: vi.fn(),
  setSelectedOrderType: vi.fn(),
};

vi.mock('../store/pos-store', () => ({
  usePOSStore: () => mockPosStore,
}));

vi.mock('../store/root-store', () => ({
  useRootStore: () => ({ user: { name: 'user1', roles: [] } }),
}));

vi.mock('react-router-dom', () => ({
  useNavigate: () => vi.fn(),
}));

vi.mock('../i18n', () => ({
  t: (key: string, params?: any) => {
    if (key === 'tables.attention_badge_label') return 'Needs attention';
    if (key === 'tables.attention_badge_tooltip')
      return `Occupied for ${params?.minutes} minutes or more — needs attention`;
    return key;
  },
}));

vi.mock('@ury/core', () => ({
  formatInvoiceTime: () => '10:00 AM',
  canCaptainTransfer: vi.fn(() => false),
  canTableTransfer: vi.fn(() => false),
  isUserRestrictedFromTableOrders: vi.fn(() => false),
  naturalCompare: (a: string, b: string) =>
    String(a).localeCompare(String(b), undefined, { numeric: true }),
  subscribeTableOccupancy: vi.fn(() => vi.fn()),
  call: { get: vi.fn() },
}));

vi.mock('@ury/ui', () => ({
  Spinner: () => <div data-testid="spinner">Loading...</div>,
  Button: ({ children, onClick, ...props }: any) => (
    <button onClick={onClick} {...props}>
      {children}
    </button>
  ),
  Badge: ({ children }: any) => <span data-testid="badge">{children}</span>,
  showToast: { success: vi.fn(), error: vi.fn() },
  cn: (...args: any[]) => args.filter(Boolean).join(' '),
}));

vi.mock('../components/TableShapeIcon', () => ({
  TableShapeIcon: ({ shape }: any) => <div data-testid="shape-icon">{shape}</div>,
}));

vi.mock('../components/TableActionsMenu', () => ({
  default: () => <div data-testid="actions-menu">Menu</div>,
}));

vi.mock('../components/TableMergeDialog', () => ({
  default: () => <div data-testid="merge-dialog" />,
}));

vi.mock('../components/TableUnmergeDialog', () => ({
  default: () => <div data-testid="unmerge-dialog" />,
}));

vi.mock('../components/TableTransferDialog', () => ({
  default: () => <div data-testid="transfer-dialog" />,
}));

vi.mock('../components/CaptainTransferDialog', () => ({
  default: () => <div data-testid="captain-transfer-dialog" />,
}));

vi.mock('../components/LayoutView', () => ({
  default: () => <div data-testid="layout-view" />,
}));

vi.mock('../components/MergeLinkConnector', () => ({
  default: () => null,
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
    restaurant_room: 'Main Hall',
    latest_invoice_time: null,
    table_shape: 'Rectangle',
    is_take_away: 0,
    no_of_seats: 4,
    ...overrides,
  };
}

async function flushAsync() {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(0);
  });
}

async function renderTablePage() {
  await act(async () => {
    render(<TableView />);
  });
  // Rooms fetch -> rooms effect -> tables fetch: two chained async stages.
  await flushAsync();
  await flushAsync();
}

describe('Table page — attention badge', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date(2026, 11, 1, 12, 0, 0));
    sessionStorage.clear();
    vi.clearAllMocks();
    mockPosStore.posProfile.tableAttention = 30;
    vi.mocked(call.get).mockImplementation(() =>
      Promise.resolve({ message: serverIsoNow() })
    );
    getRoomsMock.mockResolvedValue([{ name: 'Main Hall', branch: 'Kozhikode' }]);
    getTableCountMock.mockResolvedValue(5);
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('shows the badge on occupied tables past the threshold only', async () => {
    getTablesMock.mockResolvedValue([
      table({ name: 'T-stale', occupied: 1, latest_invoice_time: minutesAgo(45) }),
      table({ name: 'T-fresh', occupied: 1, latest_invoice_time: minutesAgo(10) }),
      table({ name: 'T-free', occupied: 0, latest_invoice_time: minutesAgo(120) }),
    ]);

    await renderTablePage();

    const staleCard = screen.getByText('T-stale').closest('[role="group"]') as HTMLElement;
    expect(
      within(staleCard).getByRole('img', { name: 'Needs attention' })
    ).toHaveAttribute('title', 'Occupied for 30 minutes or more — needs attention');

    const freshCard = screen.getByText('T-fresh').closest('[role="group"]') as HTMLElement;
    expect(within(freshCard).queryByRole('img', { name: 'Needs attention' })).toBeNull();

    const freeCard = screen.getByText('T-free').closest('[role="button"]') as HTMLElement;
    expect(within(freeCard).queryByRole('img', { name: 'Needs attention' })).toBeNull();
  });

  it('keeps the badge on disabled-but-occupied tables that stay on the grid', async () => {
    getTablesMock.mockResolvedValue([
      table({
        name: 'T-disabled-stale',
        occupied: 1,
        disabled: 1,
        latest_invoice_time: minutesAgo(45),
      }),
    ]);

    await renderTablePage();

    const card = screen.getByText('T-disabled-stale').closest('[role="group"]') as HTMLElement;
    expect(within(card).getByRole('img', { name: 'Needs attention' })).toBeInTheDocument();
  });

  it('shows no badges when the profile threshold is zero or missing', async () => {
    mockPosStore.posProfile.tableAttention = 0;
    getTablesMock.mockResolvedValue([
      table({ name: 'T-stale', occupied: 1, latest_invoice_time: minutesAgo(45) }),
    ]);

    await renderTablePage();

    expect(screen.queryByRole('img', { name: 'Needs attention' })).not.toBeInTheDocument();

    mockPosStore.posProfile.tableAttention = undefined as never;
    getTablesMock.mockResolvedValue([
      table({ name: 'T-stale', occupied: 1, latest_invoice_time: minutesAgo(45) }),
    ]);

    await renderTablePage();

    expect(screen.queryByRole('img', { name: 'Needs attention' })).not.toBeInTheDocument();
  });

  it('lights up automatically when the threshold is crossed between refreshes', async () => {
    getTablesMock.mockResolvedValue([
      table({ name: 'T-cross', occupied: 1, latest_invoice_time: minutesAgo(29) }),
    ]);

    await renderTablePage();
    expect(screen.queryByRole('img', { name: 'Needs attention' })).not.toBeInTheDocument();

    await act(async () => {
      vi.setSystemTime(new Date(2026, 11, 1, 12, 2, 0)); // 31 min elapsed now
      await vi.advanceTimersByTimeAsync(2 * MIN);
    });

    expect(screen.getByRole('img', { name: 'Needs attention' })).toBeInTheDocument();
  });

  it('clears the badge when the table transitions back to free', async () => {
    getTablesMock.mockResolvedValue([
      table({ name: 'T-flip', occupied: 1, latest_invoice_time: minutesAgo(45) }),
    ]);

    await renderTablePage();
    expect(screen.getByRole('img', { name: 'Needs attention' })).toBeInTheDocument();

    getTablesMock.mockResolvedValue([
      table({ name: 'T-flip', occupied: 0, latest_invoice_time: minutesAgo(45) }),
    ]);
    await act(async () => {
      screen.getByRole('button', { name: /^Main Hall/ }).click();
    });
    await flushAsync();
    await flushAsync();

    expect(screen.queryByRole('img', { name: 'Needs attention' })).not.toBeInTheDocument();
  });

  it('fetches the server-time offset exactly once across ticks', async () => {
    getTablesMock.mockResolvedValue([
      table({ name: 'T-stale', occupied: 1, latest_invoice_time: minutesAgo(45) }),
    ]);

    await renderTablePage();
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

    await renderTablePage();

    expect(screen.getByRole('img', { name: 'Needs attention' })).toBeInTheDocument();
  });
});
