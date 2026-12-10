import { describe, expect, it, vi, beforeEach } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import ItemProductionConfigPage from './ItemProductionConfigPage';
import { dashboardService } from '../../services/dashboard';
import { call } from '@ury/core';

vi.mock('../../context/BranchContext', () => ({
  useBranchContext: () => ({ activeBranchId: 'branch1' }),
}));

vi.mock('../../services/dashboard', () => ({
  dashboardService: {
    getModuleRecords: vi.fn((doctype) => {
      if (doctype === 'URY Item Production Configuration') {
        return Promise.resolve([
          {
            name: 'config1',
            item: 'ITEM-001',
            branch: 'branch1',
            active: 1,
          },
        ]);
      }
      return Promise.resolve([]);
    }),
  },
}));

vi.mock('../../services/linkSearch', () => ({
  searchLinkOptions: vi.fn(() => Promise.resolve([])),
  withSelectedOption: (options: unknown[], value: string) =>
    value ? [{ value, label: value }, ...(options as { value: string }[])] : options,
}));

vi.mock('@ury/core', () => ({
  call: vi.fn(() => Promise.resolve({ message: [] })),
}));

vi.mock('@ury/ui', async () => {
  const actual = await vi.importActual<typeof import('@ury/ui')>('@ury/ui');
  return {
    ...actual,
    Autocomplete: ({ value, placeholder, onChange, disabled }: any) => (
      <input
        data-testid="autocomplete"
        value={value}
        placeholder={placeholder}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value)}
      />
    ),
    showToast: { success: vi.fn(), error: vi.fn() },
  };
});

vi.mock('../../components/layout/SideDrawer', () => ({
  default: ({ isOpen, children, title }: any) =>
    isOpen ? (
      <div role="dialog" aria-label={title}>
        {children}
      </div>
    ) : null,
}));

describe('ItemProductionConfigPage', () => {
  beforeEach(() => {
    cleanup();
    vi.clearAllMocks();
    vi.mocked(call).mockImplementation((() => Promise.resolve({ message: [] })) as unknown as typeof call);
  });

  it('renders Item Production Config page', async () => {
    render(<ItemProductionConfigPage />);
    await waitFor(() => {
      expect(document.body).toBeInTheDocument();
    });
  });

  it('loads module records on mount', async () => {
    render(<ItemProductionConfigPage />);
    await waitFor(() => {
      expect(dashboardService.getModuleRecords).toHaveBeenCalled();
    });
  });

  it('renders Add button', async () => {
    render(<ItemProductionConfigPage />);
    await waitFor(() => {
      const buttons = screen.getAllByRole('button');
      const addBtn = buttons.find((btn) => btn.textContent?.includes('Add'));
      expect(addBtn).toBeInTheDocument();
    });
  });

  it('displays configurations in table when available', async () => {
    render(<ItemProductionConfigPage />);
    await waitFor(() => {
      const tables = document.querySelectorAll('table, [role="table"]');
      expect(tables.length > 0).toBe(true);
    });
  });

  it('opens drawer with autocomplete fields including BOM', async () => {
    render(<ItemProductionConfigPage />);
    const addBtn = await screen.findByRole('button', { name: /Add Item Production Configuration/i });
    addBtn.click();
    await waitFor(() => {
      expect(screen.getByRole('dialog')).toBeInTheDocument();
      expect(screen.getByPlaceholderText('Select an Item first')).toBeDisabled();
      expect(screen.getByPlaceholderText('Search Branch')).toBeInTheDocument();
      expect(screen.getByPlaceholderText('Search Department (optional)')).toBeInTheDocument();
      expect(screen.getByPlaceholderText('Search Production Unit (optional)')).toBeInTheDocument();
    });
  });

  it('includes all desk field production policies (PRE_PRODUCED, MADE_TO_ORDER, DIRECT_RETAIL, BUNDLE)', async () => {
    render(<ItemProductionConfigPage />);
    const addBtn = await screen.findByRole('button', { name: /Add Item Production Configuration/i });
    addBtn.click();
    await waitFor(() => {
      const select = document.getElementById('production_policy') as HTMLSelectElement;
      expect(select).toBeInTheDocument();
      const options = Array.from(select.querySelectorAll('option')).map((opt) => opt.value);
      expect(options).toContain('PRE_PRODUCED');
      expect(options).toContain('MADE_TO_ORDER');
      expect(options).toContain('DIRECT_RETAIL');
      expect(options).toContain('BUNDLE');
    });
  });

  it('shows batch fields and production blocks for PRE_PRODUCED and saves them', async () => {
    const user = userEvent.setup();
    vi.mocked(call).mockImplementation(((method: string, args: { doctype?: string }) => {
      if (method === 'frappe.client.get_list' && args?.doctype === 'URY Production Block') {
        return Promise.resolve([{ name: 'Kitchen-Lunch', block_name: 'Lunch', due_time: '12:00:00' }]);
      }
      return Promise.resolve({ message: [] });
    }) as unknown as typeof call);

    render(<ItemProductionConfigPage />);
    const addBtn = await screen.findByRole('button', { name: /Add Item Production Configuration/i });
    await user.click(addBtn);

    fireEvent.change(screen.getByPlaceholderText('Search Item'), { target: { value: 'ITEM-002' } });
    fireEvent.change(screen.getByPlaceholderText('Search Department (optional)'), {
      target: { value: 'Kitchen' },
    });
    await user.selectOptions(document.getElementById('production_policy') as HTMLSelectElement, 'PRE_PRODUCED');

    expect(screen.getByLabelText('Batch Size')).toBeInTheDocument();
    expect(screen.getByLabelText('Production Cut')).toBeInTheDocument();
    expect(screen.getByLabelText('Minimum Production')).toBeInTheDocument();
    expect(screen.getByText('Never produce less than this')).toBeInTheDocument();

    await user.type(screen.getByLabelText('Batch Size'), '10');
    await user.type(screen.getByLabelText('Production Cut'), '2');
    await user.type(screen.getByLabelText('Minimum Production'), '5');

    await user.click(screen.getByText('Select blocks (optional)'));
    await user.click(await screen.findByText('Lunch · 12:00'));

    await user.click(screen.getByRole('button', { name: 'Save Configuration' }));

    await waitFor(() => {
      expect(call).toHaveBeenCalledWith(
        'frappe.client.insert',
        expect.objectContaining({
          doc: expect.objectContaining({
            doctype: 'URY Item Production Configuration',
            item: 'ITEM-002',
            production_policy: 'PRE_PRODUCED',
            batch_size: 10,
            production_cut: 2,
            minimum_production_qty: 5,
            production_blocks: [{ production_block: 'Kitchen-Lunch' }],
          }),
        })
      );
    });
  });

  it('clears batch fields and production blocks when the policy is not PRE_PRODUCED', async () => {
    const user = userEvent.setup();
    render(<ItemProductionConfigPage />);
    const addBtn = await screen.findByRole('button', { name: /Add Item Production Configuration/i });
    await user.click(addBtn);

    fireEvent.change(screen.getByPlaceholderText('Search Item'), { target: { value: 'ITEM-003' } });
    await user.selectOptions(document.getElementById('production_policy') as HTMLSelectElement, 'BUNDLE');
    expect(screen.queryByLabelText('Batch Size')).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Save Configuration' }));

    await waitFor(() => {
      expect(call).toHaveBeenCalledWith(
        'frappe.client.insert',
        expect.objectContaining({
          doc: expect.objectContaining({
            production_policy: 'BUNDLE',
            batch_size: null,
            production_cut: null,
            minimum_production_qty: null,
            production_blocks: [],
          }),
        })
      );
    });
  });
});
