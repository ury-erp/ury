import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { WastagePage } from './WastagePage';
import { departmentStockService } from '../../services/departmentStock';
import { departmentStockEntryService } from '../../services/departmentStockEntry';

const auth = vi.hoisted(() => ({ roles: ['URY Department Head'] }));
vi.mock('../../context/CompanyContext', () => ({
  useCompanyContext: () => ({ activeCompanyId: 'C', setActiveCompanyId: vi.fn() }),
}));
vi.mock('../../context/BranchContext', () => ({
  useBranchContext: () => ({ activeBranchId: 'branch1', setActiveBranchId: vi.fn() }),
}));
vi.mock('../../store/useAuth', () => ({ useAuth: () => auth }));
vi.mock('../../components/DeskLink', () => ({ DeskLink: () => null }));
vi.mock('@ury/core', () => ({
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

vi.mock('../../services/departmentStock', () => ({
  WASTAGE_REASON_CATEGORIES: ['Spoilage'],
  departmentStockService: { listWastage: vi.fn(), approveWastage: vi.fn(), rejectWastage: vi.fn(), submitWastage: vi.fn() },
}));
vi.mock('../../services/departmentStockEntry', () => ({
  WASTAGE_DOCTYPE: 'URY Wastage',
  departmentStockEntryService: { getDepartments: vi.fn(), getItems: vi.fn(), cancelEntry: vi.fn() },
}));

const row = (name: string, item: string, extra = {}) => ({
  name,
  component_item: item,
  department: 'kitchen',
  wasted_qty: 5,
  status: 'Draft',
  docstatus: 0,
  wastage_source: 'Physical Audit',
  reason_category: 'Spoilage',
  valuation_amount: 500,
  ...extra,
});

describe('WastagePage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    auth.roles = ['URY Department Head'];
    vi.mocked(departmentStockEntryService.getDepartments).mockResolvedValue(access);
    vi.mocked(departmentStockEntryService.getItems).mockResolvedValue([]);
    vi.mocked(departmentStockService.listWastage).mockResolvedValue([
      row('W-1', 'Rice'),
      row('W-1', 'Oil'),
      row('W-2', 'Gin', { status: 'Submitted', docstatus: 1 }),
      row('W-3', 'Salt', { status: 'Submitted', docstatus: 2 }),
    ]);
  });
  afterEach(cleanup);

  it('lets an approver submit an approved entry', async () => {
    auth.roles = ['URY Manager'];
    vi.mocked(departmentStockService.listWastage).mockResolvedValue([row('W-4', 'Milk', { status: 'Approved' })]);
    render(<WastagePage />);
    fireEvent.click(await screen.findByText('Milk'));
    fireEvent.click(await screen.findByRole('button', { name: 'Submit' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Confirm' }));
    await waitFor(() => expect(departmentStockService.submitWastage).toHaveBeenCalledWith('W-4'));
  });

  it('only offers Save when adding wastage', async () => {
    render(<WastagePage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Add Wastage' }));
    expect(await screen.findByRole('button', { name: 'Save' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Submit' })).not.toBeInTheDocument();
  });

  it('reloads the list for the chosen department', async () => {
    render(<WastagePage />);
    await screen.findByText('Rice');
    fireEvent.change(screen.getByLabelText('Department'), { target: { value: 'bar' } });
    await waitFor(() =>
      expect(departmentStockService.listWastage).toHaveBeenLastCalledWith(
        expect.objectContaining({ branch: 'branch1', department: 'bar' })
      )
    );
  });

  it('counts entries, not rows, and leaves out cancelled ones', async () => {
    render(<WastagePage />);
    await screen.findByText('Rice');
    expect(screen.getByText('Entries').parentElement).toHaveTextContent('2');
    expect(screen.getByText('Cancelled')).toBeInTheDocument();
    expect(screen.getAllByText('AED 1500').length).toBeGreaterThan(0);
  });

  it('opens a draft for editing with every item of the entry', async () => {
    vi.mocked(departmentStockEntryService.getItems).mockResolvedValue(
      ['Rice', 'Oil'].map((code) => ({
        item_code: code,
        item_name: code,
        item_group: 'Raw',
        uom: 'Kg',
        current_qty: 9,
        valuation_rate: 1,
        is_tracked: 0,
      }))
    );
    render(<WastagePage />);
    fireEvent.click(await screen.findByText('Rice'));
    expect(screen.queryByRole('button', { name: 'Approve' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Edit' }));
    expect(await screen.findByLabelText('Wasted qty: Rice')).toHaveValue(5);
    expect(screen.getByLabelText('Wasted qty: Oil')).toHaveValue(5);
  });

  it('cancels a submitted entry after confirmation', async () => {
    vi.mocked(departmentStockEntryService.cancelEntry).mockResolvedValue({ name: 'W-2', status: '', docstatus: 2 });
    render(<WastagePage />);
    fireEvent.click(await screen.findByText('Gin'));
    fireEvent.click(screen.getByRole('button', { name: 'Cancel entry' }));
    expect(departmentStockEntryService.cancelEntry).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Confirm cancel' }));
    await waitFor(() => expect(departmentStockEntryService.cancelEntry).toHaveBeenCalledWith('URY Wastage', 'W-2'));
    await waitFor(() => expect(departmentStockService.listWastage).toHaveBeenCalledTimes(2));
  });

  it('lets a URY Manager approve a draft and shows why it failed', async () => {
    auth.roles = ['URY Manager'];
    vi.mocked(departmentStockService.approveWastage).mockRejectedValue(new Error('Not enough stock'));
    render(<WastagePage />);
    fireEvent.click(await screen.findByText('Rice'));
    fireEvent.click(screen.getByRole('button', { name: 'Approve' }));
    fireEvent.click(screen.getByRole('button', { name: 'Confirm' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Not enough stock');
  });

  it('tells a department head without a department what to do', async () => {
    vi.mocked(departmentStockEntryService.getDepartments).mockResolvedValue({
      ...access,
      restricted: true,
      departments: [],
    });
    render(<WastagePage />);
    expect(await screen.findByText(/No department is assigned to you/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Add Wastage' })).toBeNull();
  });
});
