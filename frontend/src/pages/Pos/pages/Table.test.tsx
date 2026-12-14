import { describe, it, expect, beforeEach, vi } from 'vitest';
import { render, waitFor, screen } from '@testing-library/react';
import { cleanup } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import TableView from './Table';
import { getRooms, getTables, getTableCount } from '../lib/table-api';

vi.mock('../store/root-store', () => ({
  useRootStore: () => ({
    user: {
      name: 'test-user',
      email: 'test@example.com',
    },
  }),
}));

vi.mock('../store/pos-store', () => ({
  usePOSStore: () => ({
    posProfile: {
      branch: 'test-branch',
      name: 'test-profile',
    },
    setSelectedTable: vi.fn(),
    setSelectedOrderType: vi.fn(),
  }),
}));

vi.mock('../lib/table-api', () => ({
  getRooms: vi.fn().mockResolvedValue([]),
  getTables: vi.fn().mockResolvedValue([]),
  getTableCount: vi.fn().mockResolvedValue(0),
  getVacantTablesForBranch: vi.fn().mockResolvedValue([]),
  mergeTablesBatch: vi.fn(),
  unmergeTables: vi.fn(),
}));

vi.mock('../lib/order-api', () => ({
  captainTransfer: vi.fn(),
  getTableOrder: vi.fn(),
  tableTransfer: vi.fn(),
}));

vi.mock('../lib/print', () => ({
  printOrder: vi.fn(),
}));

vi.mock('../lib/invoice-api', () => ({
  resolvePrintFormat: vi.fn(),
}));

vi.mock('@ury/core', () => ({
  canCaptainTransfer: vi.fn().mockReturnValue(false),
  canTableTransfer: vi.fn().mockReturnValue(true),
  subscribeTableOccupancy: vi.fn(() => vi.fn()),
  naturalCompare: (a?: string | null, b?: string | null) =>
    String(a ?? '').localeCompare(String(b ?? ''), undefined, { numeric: true }),
  formatInvoiceTime: (value?: string | null) => value ?? '',
}));

describe('TableView', () => {
  beforeEach(() => {
    cleanup();
  });

  it('renders without crashing', async () => {
    const { container } = render(
      <MemoryRouter>
        <TableView />
      </MemoryRouter>
    );
    await waitFor(() => {
      expect(container).toBeInTheDocument();
    }, { timeout: 3000 });
  });

  it('renders page structure', async () => {
    const { container } = render(
      <MemoryRouter>
        <TableView />
      </MemoryRouter>
    );
    await waitFor(() => {
      const divs = container.querySelectorAll('div');
      expect(divs.length).toBeGreaterThan(0);
    }, { timeout: 3000 });
  });

  it('renders as a React component', async () => {
    const { container } = render(
      <MemoryRouter>
        <TableView />
      </MemoryRouter>
    );
    expect(container.firstChild).toBeTruthy();
  });

  it('renders flex container', async () => {
    const { container } = render(
      <MemoryRouter>
        <TableView />
      </MemoryRouter>
    );
    await waitFor(() => {
      const flexDiv = container.querySelector('.flex');
      expect(flexDiv).toBeInTheDocument();
    }, { timeout: 3000 });
  });

  it('renders with h-full layout', async () => {
    const { container } = render(
      <MemoryRouter>
        <TableView />
      </MemoryRouter>
    );
    await waitFor(() => {
      const mainDiv = container.querySelector('.h-full');
      expect(mainDiv).toBeInTheDocument();
    }, { timeout: 3000 });
  });

  it('renders multiple child components', async () => {
    const { container } = render(
      <MemoryRouter>
        <TableView />
      </MemoryRouter>
    );
    await waitFor(() => {
      const divs = container.querySelectorAll('div');
      expect(divs.length).toBeGreaterThanOrEqual(3);
    }, { timeout: 3000 });
  });

  it('refreshes cached room counts from the API', async () => {
    sessionStorage.setItem('ury_room_counts_test-branch', JSON.stringify({ 'Main Hall': 7 }));
    vi.mocked(getRooms).mockResolvedValueOnce([{ name: 'Main Hall', branch: 'test-branch' }]);
    vi.mocked(getTableCount).mockResolvedValueOnce(9);

    render(<MemoryRouter><TableView /></MemoryRouter>);

    await waitFor(() => expect(getTableCount).toHaveBeenCalledWith('Main Hall', 'test-branch'));
    expect(JSON.parse(sessionStorage.getItem('ury_room_counts_test-branch')!)).toEqual({ 'Main Hall': 9 });
  });

  it('hides disabled free tables but keeps disabled occupied tables on the floor grid', async () => {
    sessionStorage.clear();
    const mockGetRooms = vi.mocked(getRooms);
    const mockGetTables = vi.mocked(getTables);
    const mockGetTableCount = vi.mocked(getTableCount);
    mockGetRooms.mockResolvedValue([{ name: 'Main Hall', branch: 'test-branch' }]);
    mockGetTableCount.mockResolvedValue(3);
    mockGetTables.mockResolvedValue([
      { name: 'T1', occupied: 0, restaurant_room: 'Main Hall' },
      { name: 'T2', occupied: 0, disabled: 1, restaurant_room: 'Main Hall' },
      { name: 'T3', occupied: 1, disabled: 1, restaurant_room: 'Main Hall' },
    ] as any);

    render(
      <MemoryRouter>
        <TableView />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText('T1')).toBeInTheDocument();
    }, { timeout: 3000 });
    expect(screen.queryByText('T2')).not.toBeInTheDocument();
    // Disabled but occupied: the open order must stay reachable for settlement.
    expect(screen.getByText('T3')).toBeInTheDocument();
  });

  it('brings a re-enabled table back after refresh', async () => {
    sessionStorage.clear();
    const user = userEvent.setup();
    const mockGetRooms = vi.mocked(getRooms);
    const mockGetTables = vi.mocked(getTables);
    const mockGetTableCount = vi.mocked(getTableCount);
    mockGetRooms.mockResolvedValue([{ name: 'Main Hall', branch: 'test-branch' }]);
    mockGetTableCount.mockResolvedValue(1);
    mockGetTables
      .mockResolvedValueOnce([
        { name: 'T1', occupied: 0, disabled: 1, restaurant_room: 'Main Hall' },
      ] as any)
      .mockResolvedValueOnce([
        { name: 'T1', occupied: 0, disabled: 0, restaurant_room: 'Main Hall' },
      ] as any);

    render(
      <MemoryRouter>
        <TableView />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.queryByText('T1')).not.toBeInTheDocument();
    }, { timeout: 3000 });

    // Re-selecting the current room forces a fresh load (useCache: false),
    // the same path the refresh buttons take.
    await user.click(screen.getByText('Main Hall'));

    await waitFor(() => {
      expect(screen.getByText('T1')).toBeInTheDocument();
    }, { timeout: 3000 });
    // Mount fetch + at least one forced refresh fetch.
    expect(mockGetTables.mock.calls.length).toBeGreaterThanOrEqual(2);
  });
});
