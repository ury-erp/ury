import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { StockCorrectionPage } from './StockCorrectionPage';
import { StockCorrectionDoc, departmentStockEntryService as service } from '../../services/departmentStockEntry';

const auth = vi.hoisted(() => ({ roles: ['URY Department Head'] }));
vi.mock('../../context/CompanyContext', () => ({
  useCompanyContext: () => ({ activeCompanyId: 'C', setActiveCompanyId: vi.fn() }),
}));
vi.mock('../../context/BranchContext', () => ({
  useBranchContext: () => ({ activeBranchId: 'branch1', setActiveBranchId: vi.fn() }),
}));
vi.mock('../../store/useAuth', () => ({ useAuth: () => auth }));
vi.mock('../../components/DeskLink', () => ({ DeskLink: () => null }));
vi.mock('@ury/core', async (importOriginal) => ({
  normalizeFrappeTime: (await importOriginal<typeof import('@ury/core')>()).normalizeFrappeTime,
  formatCurrency: (amount: number) => `AED ${amount}`,
  parseFrappeError: (err: Error, fallback: string) => err.message || fallback,
}));

const access = {
  restricted: false,
  departments: [
    { name: 'kitchen', department_name: 'Kitchen', branch: 'branch1', company: 'C', warehouse: 'Kitchen - U' },
    { name: 'bar', department_name: 'Bar', branch: 'branch1', company: 'C', warehouse: 'Bar - U' },
  ],
  permissions: {
    'URY Wastage': { create: true, submit: true, cancel: true },
    'Stock Correction': { create: true, submit: true, cancel: true },
  },
};

vi.mock('../../services/departmentStockEntry', () => ({
  CORRECTION_DOCTYPE: 'Stock Correction',
  departmentStockEntryService: {
    getDepartments: vi.fn(),
    getItems: vi.fn(),
    listStockCorrections: vi.fn(),
    getStockCorrection: vi.fn(),
    cancelEntry: vi.fn(),
  },
}));

const correction = (extra: Partial<StockCorrectionDoc> = {}): StockCorrectionDoc => ({
  name: 'STK-1',
  department: 'kitchen',
  set_warehouse: 'Kitchen - U',
  posting_date: '2026-12-01',
  posting_time: '9:05:1.123',
  edit_posting_date: 1,
  status: 'Submitted',
  docstatus: 1,
  owner: 'head@example.com',
  items: [{ item_code: 'Rice', qty: 8, current_qty: 10, quantity_difference: -2, amount_difference: -40 }],
  ...extra,
});

const openRow = async (doc: StockCorrectionDoc) => {
  vi.mocked(service.getStockCorrection).mockResolvedValue(doc);
  render(<StockCorrectionPage />);
  fireEvent.click(await screen.findByText('STK-1'));
  await screen.findByText('Rice');
};

describe('StockCorrectionPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(service.getDepartments).mockResolvedValue(access);
    vi.mocked(service.getItems).mockResolvedValue([]);
    vi.mocked(service.listStockCorrections).mockResolvedValue([
      {
        name: 'STK-1',
        department: 'kitchen',
        branch: 'branch1',
        warehouse: 'Kitchen - U',
        posting_date: '2026-12-01',
        status: 'Submitted',
        docstatus: 1,
        owner: 'head@example.com',
        item_count: 1,
        correction_type: 'Raw',
        amount_difference: -40,
      },
    ]);
  });
  afterEach(cleanup);

  it('filters the list by department', async () => {
    render(<StockCorrectionPage />);
    await screen.findByText('STK-1');
    fireEvent.change(screen.getByLabelText('Department'), { target: { value: 'bar' } });
    await waitFor(() =>
      expect(service.listStockCorrections).toHaveBeenLastCalledWith(expect.objectContaining({ department: 'bar' }))
    );
  });

  it('cancels a submitted correction after confirmation', async () => {
    vi.mocked(service.cancelEntry).mockResolvedValue({ name: 'STK-1', status: 'Cancelled', docstatus: 2 });
    await openRow(correction());
    fireEvent.click(screen.getByRole('button', { name: 'Cancel entry' }));
    fireEvent.click(screen.getByRole('button', { name: 'Confirm cancel' }));
    await waitFor(() => expect(service.cancelEntry).toHaveBeenCalledWith('Stock Correction', 'STK-1'));
  });

  it('offers no action while a correction is queued', async () => {
    await openRow(correction({ status: 'Queued' }));
    expect(screen.queryByRole('button', { name: 'Cancel entry' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Edit' })).toBeNull();
  });

  it('shows the correction type in the list, the details and the edit form', async () => {
    await openRow(correction({ status: 'Draft', docstatus: 0, correction_type: 'Processed' }));
    expect(screen.getByRole('cell', { name: 'Raw' })).toBeInTheDocument();
    expect(screen.getByText('Processed')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Edit' }));
    await screen.findByText(/Edit Stock Correction/);
    expect(screen.getByText('Processed')).toBeInTheDocument();
  });

  it('edits a draft with its own posting date and time', async () => {
    await openRow(correction({ status: 'Draft', docstatus: 0 }));
    fireEvent.click(screen.getByRole('button', { name: 'Edit' }));
    expect(await screen.findByLabelText('Posting time')).toHaveValue('09:05:01');
    expect(service.getItems).toHaveBeenCalledWith('kitchen', '2026-12-01', '09:05:01');
  });
});
