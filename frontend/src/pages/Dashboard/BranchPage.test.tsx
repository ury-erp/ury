import { describe, expect, it, vi, beforeEach } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { call } from '@ury/core';
import BranchPage from './BranchPage';

const mockBranches = Object.freeze([
  {
    name: 'Kozhikode',
    branch_name: 'Kozhikode',
    company: 'Default Company',
    custom_no_taxes: 0,
    custom_invoice_series_prefix: 'INV-KZK-',
    custom_aggregator_series_prefix: 'AGG-KZK-',
    custom_active_menu: 'Main Menu',
    custom_menu_for_room: [{ name: 'row1', room: 'Room1', menu: 'Main Menu' }],
    custom_order_type_menu: [],
    user: [{ name: 'urow1', user: 'test@example.com' }],
  },
]);

const mockMenus = Object.freeze([
  { name: 'Menu1', menu_name: 'Main Menu' },
]);

const mockRooms = Object.freeze([
  { name: 'Room1' },
]);

vi.mock('../../context/BranchContext', () => ({
  useBranchContext: vi.fn(() => ({
    activeBranchId: 'Kozhikode',
    branches: mockBranches,
  })),
}));

vi.mock('../../services/dashboard', async (importOriginal) => {
  const actual = await importOriginal<any>();
  return {
    ...actual,
    dashboardService: {
      getModuleRecords: vi.fn().mockImplementation(async (doctype: string) => {
        if (doctype === 'URY Menu') {
          return mockMenus;
        }
        if (doctype === 'URY Room') {
          return mockRooms;
        }
        return [];
      }),
    },
  };
});

vi.mock('@ury/core', async (importOriginal) => {
  const actual = await importOriginal<any>();
  return {
    ...actual,
    call: vi.fn().mockImplementation(async (method: string, params: any) => {
      if (method === 'frappe.client.get_list' && params.doctype === 'Branch') {
        return { message: mockBranches };
      }
      if (method === 'frappe.client.get_list' && params.doctype === 'Company') {
        return { message: [{ name: 'Default Company' }] };
      }
      if (method === 'frappe.client.get' && params.doctype === 'Branch') {
        return { message: mockBranches[0] };
      }
      return { message: [] };
    }),
    getLoggedUser: vi.fn().mockResolvedValue('test@example.com'),
  };
});

vi.mock('@ury/ui', async (importOriginal) => {
  const actual = await importOriginal<any>();
  return {
    ...actual,
    showToast: {
      error: vi.fn(),
      success: vi.fn(),
      warning: vi.fn(),
    },
  };
});

describe('BranchPage', () => {
  beforeEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it('shows page with buttons', async () => {
    render(<BranchPage />);
    await waitFor(() => {
      const buttons = screen.getAllByRole('button');
      expect(buttons.length).toBeGreaterThan(0);
    }, { timeout: 5000 });
  });

  it('renders a list of branches', async () => {
    render(<BranchPage />);
    await waitFor(() => {
      expect(screen.getByText('Kozhikode')).toBeInTheDocument();
    }, { timeout: 5000 });
  });

  it('displays branch location information', async () => {
    render(<BranchPage />);
    await waitFor(() => {
      expect(screen.getByText('Kozhikode')).toBeInTheDocument();
    }, { timeout: 5000 });
  });

  it('displays branch fiscal identification headers and values in table list', async () => {
    render(<BranchPage />);
    await waitFor(() => {
      expect(screen.getByText('Invoice Prefix')).toBeInTheDocument();
      expect(screen.getByText('Aggregator Prefix')).toBeInTheDocument();
      expect(screen.getByText('Company')).toBeInTheDocument();
      expect(screen.getByText('Default Menu')).toBeInTheDocument();
      expect(screen.getByText('INV-KZK-')).toBeInTheDocument();
      expect(screen.getByText('AGG-KZK-')).toBeInTheDocument();
      expect(screen.getByText('Default Company')).toBeInTheDocument();
      expect(screen.getByText('Main Menu')).toBeInTheDocument();
    }, { timeout: 5000 });
  });

  it('never reads or writes URY Restaurant', async () => {
    render(<BranchPage />);
    await waitFor(() => {
      expect(screen.getByText('INV-KZK-')).toBeInTheDocument();
    }, { timeout: 5000 });
    const calls = vi.mocked(call).mock.calls;
    expect(JSON.stringify(calls)).not.toContain('URY Restaurant');
  });

  it('saves the full Branch doc via frappe.client.save, keeping user rows', async () => {
    render(<BranchPage />);
    await waitFor(() => {
      expect(screen.getByText('INV-KZK-')).toBeInTheDocument();
    }, { timeout: 5000 });
    fireEvent.click(screen.getByTitle('Edit Branch'));
    const prefix = await screen.findByPlaceholderText('e.g. INV-', undefined, { timeout: 5000 });
    await waitFor(() => expect((prefix as HTMLInputElement).value).toBe('INV-KZK-'));
    fireEvent.change(prefix, { target: { value: 'INV-NEW-' } });
    fireEvent.click(screen.getByText('Save'));
    await waitFor(() => {
      const saveCall = vi.mocked(call).mock.calls.find((c) => c[0] === 'frappe.client.save');
      expect(saveCall).toBeTruthy();
      const doc = (saveCall![1] as any).doc;
      expect(doc.custom_invoice_series_prefix).toBe('INV-NEW-');
      expect(doc.user).toEqual([{ name: 'urow1', user: 'test@example.com' }]);
      expect(doc.custom_menu_for_room).toEqual([{ name: 'row1', room: 'Room1', menu: 'Main Menu' }]);
      expect(doc.company).toBe('Default Company');
    }, { timeout: 5000 });
  });
});
