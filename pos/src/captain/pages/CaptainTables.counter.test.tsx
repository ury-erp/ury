import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import CaptainTables from './CaptainTables';
import { usePOSStore } from '../../store/pos-store';

const { navigate, selectCounter, context, getTableOrder } = vi.hoisted(() => ({
  navigate: vi.fn(),
  selectCounter: vi.fn(() => Promise.resolve()),
  context: { user: 'waiter-001', counters: [] as string[] },
  getTableOrder: vi.fn(),
}));

vi.mock('@ury/core', async () => ({
  ...(await vi.importActual<typeof import('@ury/core')>('@ury/core')),
  subscribeTableOccupancy: vi.fn(() => vi.fn()),
}));

vi.mock('../hooks/useCaptainContext', () => ({
  useCaptainContext: () => ({
    context,
    capabilities: { canAccessOtherCaptainsTables: false },
    branch: 'Mumbai',
    rooms: [{ name: 'Hall A' }],
    isLoading: false,
    error: null,
  }),
}));

vi.mock('../../lib/table-api', () => ({
  getRooms: vi.fn().mockResolvedValue([{ name: 'Hall A' }]),
  getTables: vi.fn().mockResolvedValue([{ name: 'T1', occupied: 0 }]),
  checkTableReservation: vi.fn().mockResolvedValue(null),
}));
vi.mock('../../lib/table-utils', () => ({
  getMergeGroupMembers: vi.fn(() => []),
  sortTablesByMergeGroups: vi.fn((tables) => tables),
  filterOperationalTables: vi.fn((tables) => tables),
  formatReservationTime: vi.fn(),
  isReservationLockWindowActive: vi.fn(() => false),
}));
vi.mock('../../lib/order-api', async () => ({
  ...(await vi.importActual<typeof import('../../lib/order-api')>('../../lib/order-api')),
  getTableOrder,
}));
vi.mock('../lib/captain-table-api', () => ({
  getActiveTableOrders: vi.fn().mockResolvedValue(new Map()),
  getUserFullNames: vi.fn().mockResolvedValue(new Map()),
}));
vi.mock('../components/CaptainTableCard', () => ({
  default: ({ table, onTap }: any) => <button onClick={onTap}>{table.name}</button>,
}));
vi.mock('react-router-dom', () => ({ useNavigate: () => navigate }));

const tapTable = async () => userEvent.click(await screen.findByText('T1'));

describe('CaptainTables counter question', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    sessionStorage.clear();
    context.counters = ['C1', 'C2'];
    getTableOrder.mockResolvedValue({ message: null });
    usePOSStore.setState({ selectCounter });
  });

  it('asks with two open counters and starts on the chosen one, marked next time', async () => {
    const { unmount } = render(<CaptainTables />);
    await tapTable();
    expect(await screen.findByText('Which counter?')).toBeInTheDocument();
    await userEvent.click(screen.getByText('C2'));

    await waitFor(() => expect(navigate).toHaveBeenCalledWith('/order/table/T1'));
    expect(selectCounter).toHaveBeenCalledWith('C2');
    unmount();

    render(<CaptainTables />);
    await tapTable();
    expect(await screen.findByText('C2')).toHaveAttribute('aria-pressed', 'true');
  });

  it('does not ask with one open counter', async () => {
    context.counters = ['C1'];
    render(<CaptainTables />);
    await tapTable();

    await waitFor(() => expect(navigate).toHaveBeenCalledWith('/order/table/T1'));
    expect(selectCounter).toHaveBeenCalledWith('C1');
    expect(screen.queryByText('Which counter?')).not.toBeInTheDocument();
  });

  it('does not ask for a table with an order', async () => {
    getTableOrder.mockResolvedValue({ message: { name: 'INV-1', docstatus: 0, invoice_printed: 0 } });
    render(<CaptainTables />);
    await tapTable();

    await waitFor(() => expect(navigate).toHaveBeenCalledWith('/order/table/T1'));
    expect(selectCounter).not.toHaveBeenCalled();
    expect(screen.queryByText('Which counter?')).not.toBeInTheDocument();
  });

  it('starts nothing when the question is closed', async () => {
    render(<CaptainTables />);
    await tapTable();
    await userEvent.click(await screen.findByLabelText('Close'));

    expect(screen.queryByText('Which counter?')).not.toBeInTheDocument();
    expect(navigate).not.toHaveBeenCalled();
    expect(selectCounter).not.toHaveBeenCalled();
  });
});
