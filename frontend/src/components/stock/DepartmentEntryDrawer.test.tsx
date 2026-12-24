import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { DepartmentEntryDrawer } from './DepartmentEntryDrawer';
import { departmentStockEntryService as service } from '../../services/departmentStockEntry';

vi.mock('../../services/departmentStockEntry', () => ({
  departmentStockEntryService: { getItems: vi.fn(), saveWastage: vi.fn(), saveStockCorrection: vi.fn() },
}));
vi.mock('@ury/core', () => ({
  formatCurrency: (amount: number) => `AED ${amount}`,
  parseFrappeError: (err: Error, fallback: string) => err.message || fallback,
}));

const department = (name: string) => ({
  name,
  department_name: name,
  branch: 'B1',
  company: 'C1',
  warehouse: `${name} - U`,
});
const item = (code: string, qty: number, extra = {}) => ({
  item_code: code,
  item_name: code,
  item_group: 'Raw',
  uom: 'Kg',
  current_qty: qty,
  valuation_rate: 20,
  is_tracked: 0,
  ...extra,
});

const onSaved = vi.fn();
const open = (props: Partial<React.ComponentProps<typeof DepartmentEntryDrawer>> = {}) =>
  render(
    <DepartmentEntryDrawer
      kind="correction"
      departments={[department('Kitchen')]}
      initialDepartment=""
      canSubmit
      onClose={vi.fn()}
      onSaved={onSaved}
      {...props}
    />
  );
const enter = async (label: string, value: string) =>
  fireEvent.change(await screen.findByLabelText(label), { target: { value } });
const press = (name: string) => fireEvent.click(screen.getByRole('button', { name }));

describe('DepartmentEntryDrawer', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(service.getItems).mockResolvedValue([
      item('Rice', 10),
      item('Oil', 4),
      item('Salt', 0),
      item('Wine', 3, { is_tracked: 1 }),
    ]);
    const saved = { name: 'DOC-1', status: 'Submitted', docstatus: 1 };
    vi.mocked(service.saveStockCorrection).mockResolvedValue(saved);
    vi.mocked(service.saveWastage).mockResolvedValue(saved);
  });
  afterEach(cleanup);

  it('saves only the rows that were counted, keeping a typed zero', async () => {
    open();
    await enter('Counted qty: Rice', '0');
    press('Save draft');
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
    expect(service.saveStockCorrection).toHaveBeenCalledWith(
      expect.objectContaining({ department: 'Kitchen', items: [{ item_code: 'Rice', qty: 0 }], submit: false })
    );
  });

  it('treats a cleared count as not counted', async () => {
    open();
    await enter('Counted qty: Rice', '5');
    await enter('Counted qty: Rice', '');
    press('Save draft');
    expect(await screen.findByRole('alert')).toHaveTextContent('Enter the counted quantity');
    expect(service.saveStockCorrection).not.toHaveBeenCalled();
  });

  it('shows the quantity and value difference', async () => {
    open();
    await enter('Counted qty: Rice', '7.5');
    expect(screen.getByText('-2.5')).toBeInTheDocument();
    expect(screen.getByText('AED -50')).toBeInTheDocument();
  });

  it('submits only after a second click', async () => {
    open();
    await enter('Counted qty: Rice', '7');
    press('Submit');
    expect(service.saveStockCorrection).not.toHaveBeenCalled();
    press('Confirm submit');
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
    expect(service.saveStockCorrection).toHaveBeenCalledWith(expect.objectContaining({ submit: true }));
  });

  it('needs a reason and a quantity above zero for wastage', async () => {
    open({ kind: 'wastage' });
    await enter('Wasted qty: Rice', '0');
    press('Save draft');
    expect(await screen.findByRole('alert')).toHaveTextContent('Select a reason');
    fireEvent.change(screen.getByLabelText('Reason'), { target: { value: 'Spoilage' } });
    press('Save draft');
    expect(await screen.findByRole('alert')).toHaveTextContent('above zero for Rice');
    await enter('Wasted qty: Rice', '0.5');
    press('Save draft');
    await waitFor(() =>
      expect(service.saveWastage).toHaveBeenCalledWith(
        expect.objectContaining({ reason_category: 'Spoilage', items: [{ item_code: 'Rice', qty: 0.5 }] })
      )
    );
  });

  it('shows the server message and keeps what was typed', async () => {
    vi.mocked(service.saveStockCorrection).mockRejectedValue(new Error('Not enough stock'));
    open();
    await enter('Counted qty: Rice', '7');
    press('Save draft');
    expect(await screen.findByRole('alert')).toHaveTextContent('Not enough stock');
    expect(screen.getByLabelText('Counted qty: Rice')).toHaveValue(7);
    expect(onSaved).not.toHaveBeenCalled();
  });

  it('filters by search and zero stock but keeps entered rows', async () => {
    open();
    await enter('Counted qty: Salt', '2');
    fireEvent.click(screen.getByLabelText('Hide zero stock'));
    expect(screen.getByText('Salt')).toBeInTheDocument();
    await enter('Counted qty: Salt', '');
    expect(screen.queryByText('Salt')).toBeNull();
    fireEvent.change(screen.getByLabelText('Search items'), { target: { value: 'oil' } });
    expect(screen.queryByText('Rice')).toBeNull();
    expect(screen.getByText('Oil')).toBeInTheDocument();
  });

  it('does not accept batch or serial tracked items', async () => {
    open();
    expect(await screen.findByLabelText('Counted qty: Wine')).toBeDisabled();
  });

  it('clears the quantities when the department changes', async () => {
    open({ departments: [department('Kitchen'), department('Bar')], initialDepartment: 'Kitchen' });
    await enter('Counted qty: Rice', '7');
    fireEvent.change(screen.getByLabelText('Entry department'), { target: { value: 'Bar' } });
    await waitFor(() => expect(service.getItems).toHaveBeenLastCalledWith('Bar', undefined, undefined));
    expect(await screen.findByLabelText('Counted qty: Rice')).toHaveValue(null);
  });

  it('loads a draft and reports items that have left the department', async () => {
    open({
      draft: {
        name: 'STK-1',
        department: 'Kitchen',
        items: [
          { item_code: 'Rice', qty: 8 },
          { item_code: 'Gone', qty: 1 },
        ],
      },
    });
    expect(await screen.findByLabelText('Counted qty: Rice')).toHaveValue(8);
    expect(screen.getByText(/removed when you save: Gone/)).toBeInTheDocument();
    expect(screen.getByLabelText('Entry department')).toBeDisabled();
    press('Save draft');
    await waitFor(() =>
      expect(service.saveStockCorrection).toHaveBeenCalledWith(expect.objectContaining({ name: 'STK-1' }))
    );
  });
});
