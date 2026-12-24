import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import ProductionBoardPage from './ProductionBoardPage';
import { chefProductionService, type ChefBlock, type ChefDepartment, type ChefQueueResponse } from '../../services/chefProduction';

const mockAuthState: { isManager: boolean; roles: string[] } = { isManager: false, roles: ['URY Department Head'] };
vi.mock('../../store/useAuth', () => ({
  useAuth: () => ({
    user: 'chef@example.com',
    roles: mockAuthState.roles,
    fullName: 'Chef',
    isLoading: false,
    error: null,
    isManager: mockAuthState.isManager,
  }),
}));

vi.mock('../../context/BranchContext', () => ({
  useBranchContext: () => ({ activeBranchId: 'Half and Honey', activeBranch: { id: 'Half and Honey', name: 'Half and Honey' } }),
}));

vi.mock('../../services/chefProduction', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/chefProduction')>();
  return {
    ...actual,
    chefProductionService: {
      getProductionQueue: vi.fn(),
      getDepartmentRawMaterials: vi.fn(),
      updateProductionQuantities: vi.fn(),
      submitProductionPlan: vi.fn(),
      prepareDepartmentProduction: vi.fn(),
      refreshBlockPlan: vi.fn(),
    },
  };
});

const draftDepartment: ChefDepartment = {
  department: 'Hot Kitchen',
  department_warehouse: 'Hot Kitchen - HH',
  production_plan: 'MFG-PP-0001',
  docstatus: 0,
  erpnext_status: 'Draft',
  production_state: 'Awaiting Materials',
  link_state: 'live',
  execution_state: 'awaiting_materials',
  can_edit: true,
  can_submit: true,
  can_prepare: false,
  blockers: [],
  totals: { items: 1, planned_qty: 20, production_qty: 22 },
  blocks: [],
  items: [
    {
      row_name: 'row-1',
      row_key: 'row-1',
      item_code: 'BIRYANI',
      item_name: 'Chicken Biryani',
      stock_uom: 'Nos',
      production_policy: 'MADE_TO_ORDER',
      planned_qty: 20,
      production_qty: 22,
      is_sub_assembly: false,
      derived_qty: false,
      last_weekday_qty: 18,
      last_weekday_date: '2026-11-20',
      produced_qty: null,
      sizing: null,
    },
  ],
};

const submittedDepartment: ChefDepartment = {
  ...draftDepartment,
  department: 'Pastry',
  production_plan: 'MFG-PP-0002',
  docstatus: 1,
  erpnext_status: 'Not Started',
  can_edit: false,
  can_submit: false,
  can_prepare: true,
  blockers: [{ type: 'store_shortage', message: 'Flour short by 2 Kg' }],
  items: [
    {
      ...draftDepartment.items[0],
      row_name: 'row-9',
      row_key: 'row-9',
      production_policy: 'PRE_PRODUCED',
      item_code: 'CAKE',
      item_name: 'Lemon Cake',
      last_weekday_qty: null,
      last_weekday_date: null,
      produced_qty: 0,
    },
  ],
};

const blockPayload = (overrides: Partial<ChefBlock>): ChefBlock => ({
  ...draftDepartment,
  department: 'Bakery',
  department_warehouse: 'Bakery - HH',
  production_plan: 'MFG-PP-LUNCH',
  production_block: 'BLK-LUNCH',
  block_name: 'Lunch',
  due_time: '12:00',
  sequence: 2,
  release_at: '2026-11-27T10:00:00.000Z',
  releasable: false,
  release_reasons: ['Not released before 27 Nov 2026 10:00.'],
  indicative: true,
  refreshed_at: null,
  override_reason: null,
  can_submit: true,
  ...overrides,
});

/** Bakery: a submitted Breakfast block and a Draft Lunch block that is the default tab. */
const bakeryDepartment = (lunch: Partial<ChefBlock> = {}): ChefDepartment => {
  const breakfast = blockPayload({
    production_plan: 'MFG-PP-BREAKFAST',
    production_block: 'BLK-BREAKFAST',
    block_name: 'Breakfast',
    due_time: '08:00',
    sequence: 1,
    docstatus: 1,
    erpnext_status: 'Not Started',
    releasable: true,
    release_reasons: [],
    indicative: false,
    refreshed_at: '2026-11-27T02:30:00.000Z',
    can_submit: false,
  });
  const lunchBlock = blockPayload({ ...lunch });
  return { ...lunchBlock, department: 'Bakery', blocks: [breakfast, lunchBlock] };
};

const queue = (departments: ChefDepartment[], overrides: Partial<ChefQueueResponse> = {}): ChefQueueResponse => ({
  branch: 'Half and Honey',
  branches: ['Half and Honey'],
  plan_date: '2026-11-27',
  sales_plan: 'SP-2026-00001',
  sales_plan_status: 'Locked for Production',
  departments,
  totals: { items_to_prepare: 18, items_prepared: 0, production_qty: 107, material_shortages: 4 },
  ...overrides,
});

const renderPage = () =>
  render(
    <MemoryRouter>
      <ProductionBoardPage />
    </MemoryRouter>,
  );

const card = async (department: string) => {
  const heading = await screen.findByRole('button', { name: department, expanded: true });
  return heading.closest('div.overflow-hidden') as HTMLElement;
};

describe('ProductionBoardPage', () => {
  beforeEach(() => {
    vi.mocked(chefProductionService.getProductionQueue).mockResolvedValue(queue([draftDepartment, submittedDepartment]));
  });

  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it('renders one card per department Production Plan with server values', async () => {
    renderPage();
    const hot = await card('Hot Kitchen');
    expect(within(hot).getByText('Chicken Biryani')).toBeInTheDocument();
    expect(within(hot).getByText('BIRYANI')).toBeInTheDocument();
    expect(within(hot).getByText('18')).toBeInTheDocument();
    // History shows the quantity only, no date under it.
    expect(within(hot).queryByText(/Fri|20 Nov/)).toBeNull();
    expect(within(hot).getByText('Previous Production Qty')).toBeInTheDocument();
    const pastry = await card('Pastry');
    expect(within(pastry).getByText('No history')).toBeInTheDocument();
    expect(within(pastry).getByText('Flour short by 2 Kg')).toBeInTheDocument();
  });

  it('makes Production Qty editable only on Draft plans', async () => {
    renderPage();
    const hot = await card('Hot Kitchen');
    expect(within(hot).getByLabelText('Production quantity for Chicken Biryani')).toBeInTheDocument();
    expect(within(hot).getByRole('button', { name: /Submit plan/ })).toBeInTheDocument();
    expect(within(hot).queryByRole('button', { name: /Prepare Production/ })).toBeNull();

    const pastry = await card('Pastry');
    expect(within(pastry).queryByLabelText('Production quantity for Lemon Cake')).toBeNull();
    expect(within(pastry).getByRole('button', { name: /Prepare Production/ })).toBeInTheDocument();
    expect(within(pastry).queryByRole('button', { name: /Submit plan/ })).toBeNull();
  });

  it('saves only changed quantities and reloads', async () => {
    vi.mocked(chefProductionService.updateProductionQuantities).mockResolvedValue({ production_plan: 'MFG-PP-0001', changed: 1, warnings: [] });
    const user = userEvent.setup();
    renderPage();
    const hot = await card('Hot Kitchen');
    const input = within(hot).getByLabelText('Production quantity for Chicken Biryani');
    await user.clear(input);
    await user.type(input, '30');
    await user.click(within(hot).getByRole('button', { name: /Save quantities/ }));
    await waitFor(() =>
      expect(chefProductionService.updateProductionQuantities).toHaveBeenCalledWith('MFG-PP-0001', [
        { row_name: 'row-1', item_code: 'BIRYANI', production_qty: 30 },
      ]),
    );
    expect(chefProductionService.getProductionQueue).toHaveBeenCalledTimes(2);
  });

  it('prepares after confirmation through the Chef UI endpoint', async () => {
    vi.mocked(chefProductionService.prepareDepartmentProduction).mockResolvedValue({
      status: 'processing',
      production_plan: 'MFG-PP-0002',
    });
    const user = userEvent.setup();
    renderPage();
    const pastry = await card('Pastry');
    await user.click(within(pastry).getByRole('button', { name: /Prepare Production/ }));
    const dialog = await screen.findByRole('dialog');
    await user.click(within(dialog).getByRole('button', { name: 'Prepare Production' }));
    await waitFor(() => expect(chefProductionService.prepareDepartmentProduction).toHaveBeenCalledWith('MFG-PP-0002'));
  });

  it('opens the raw materials popup and loads it only on demand', async () => {
    vi.mocked(chefProductionService.getDepartmentRawMaterials).mockResolvedValue({
      production_plan: 'MFG-PP-0001',
      department: 'Hot Kitchen',
      department_warehouse: 'Hot Kitchen - HH',
      store_warehouse: 'Stores - HH',
      rows: [
        {
          item_code: 'RICE',
          item_name: 'Basmati Rice',
          stock_uom: 'Kg',
          required_qty: 4.4,
          department_available: 1,
          department_shortage: 3.4,
          store_available: 10,
          store_shortage: 0,
        },
      ],
      blockers: [],
      totals: { items: 1, short_items: 1 },
    });
    const user = userEvent.setup();
    renderPage();
    const hot = await card('Hot Kitchen');
    expect(chefProductionService.getDepartmentRawMaterials).not.toHaveBeenCalled();
    await user.click(within(hot).getByRole('button', { name: /Raw materials/ }));
    const dialog = await screen.findByRole('dialog');
    expect(await within(dialog).findByText('Basmati Rice')).toBeInTheDocument();
    expect(within(dialog).getByText('1 short')).toBeInTheDocument();
    expect(chefProductionService.getDepartmentRawMaterials).toHaveBeenCalledWith('MFG-PP-0001');
  });

  it('shows an empty state when the date has no approved Sales Plan', async () => {
    vi.mocked(chefProductionService.getProductionQueue).mockResolvedValue(
      queue([], { sales_plan: null, sales_plan_status: null }),
    );
    renderPage();
    expect(await screen.findByText('No approved Sales Plan for Half and Honey on this date.')).toBeInTheDocument();
  });

  it('shows a "no plan yet" note for a department without a Production Plan', async () => {
    vi.mocked(chefProductionService.getProductionQueue).mockResolvedValue(
      queue([{ ...draftDepartment, production_plan: null, docstatus: null, link_state: 'none', items: [], can_edit: false, can_submit: false }]),
    );
    renderPage();
    expect(
      await screen.findByText('No Production Plan yet. It is created once the Sales Plan is Locked for Production.'),
    ).toBeInTheDocument();
  });

  it('shows the item production policy in its own column, not as a badge beside the name', async () => {
    renderPage();
    const hot = await card('Hot Kitchen');
    expect(within(hot).getByRole('columnheader', { name: 'Policy' })).toBeInTheDocument();
    expect(within(hot).getByText('Made to Order')).toBeInTheDocument();
    expect(within(hot).queryByText('Sub-assembly')).toBeNull();
    const pastry = await card('Pastry');
    expect(within(pastry).getByText('Pre-produced')).toBeInTheDocument();
  });

  it('shows a stock-covered sub-assembly with 0 in an editable field and saves it by item code', async () => {
    const subAssembly = {
      ...draftDepartment.items[0],
      row_name: null,
      row_key: 'item:BASE',
      item_code: 'BASE',
      item_name: 'Biryani Base',
      production_policy: 'PRE_PRODUCED' as const,
      planned_qty: 8,
      production_qty: 0,
      is_sub_assembly: true,
      derived_qty: true,
      last_weekday_qty: null,
      last_weekday_date: null,
    };
    vi.mocked(chefProductionService.getProductionQueue).mockResolvedValue(
      queue([{ ...draftDepartment, items: [subAssembly, draftDepartment.items[0]] }]),
    );
    vi.mocked(chefProductionService.updateProductionQuantities).mockResolvedValue({ production_plan: 'MFG-PP-0001', changed: 1, warnings: [] });
    const user = userEvent.setup();
    renderPage();
    const hot = await card('Hot Kitchen');
    const input = within(hot).getByLabelText('Production quantity for Biryani Base') as HTMLInputElement;
    expect(input.value).toBe('0');
    expect(within(hot).queryByText(/must be greater than 0/)).toBeNull();
    await user.clear(input);
    await user.type(input, '9');
    await user.click(within(hot).getByRole('button', { name: /Save quantities/ }));
    await waitFor(() =>
      expect(chefProductionService.updateProductionQuantities).toHaveBeenCalledWith('MFG-PP-0001', [
        { row_name: null, item_code: 'BASE', production_qty: 9 },
      ]),
    );
  });

  it('allows 0 on a sub-assembly but not on a directly planned item', async () => {
    const subAssembly = {
      ...draftDepartment.items[0],
      row_name: 'row-base',
      row_key: 'row-base',
      item_code: 'BASE',
      item_name: 'Biryani Base',
      production_policy: 'PRE_PRODUCED' as const,
      production_qty: 5,
      is_sub_assembly: true,
      derived_qty: true,
    };
    vi.mocked(chefProductionService.getProductionQueue).mockResolvedValue(
      queue([{ ...draftDepartment, items: [subAssembly, draftDepartment.items[0]] }]),
    );
    const user = userEvent.setup();
    renderPage();
    const hot = await card('Hot Kitchen');
    await user.clear(within(hot).getByLabelText('Production quantity for Biryani Base'));
    expect(within(hot).queryByText(/must be greater than 0/)).toBeNull();
    expect(within(hot).getByRole('button', { name: /Save quantities/ })).toBeEnabled();
    await user.clear(within(hot).getByLabelText('Production quantity for Chicken Biryani'));
    expect(within(hot).getByText(/must be greater than 0/)).toBeInTheDocument();
    expect(within(hot).getByRole('button', { name: /Save quantities/ })).toBeDisabled();
  });

  it('renders block tabs with an Indicative badge on the indicative block', async () => {
    vi.mocked(chefProductionService.getProductionQueue).mockResolvedValue(queue([bakeryDepartment()]));
    renderPage();
    const bakery = await card('Bakery');
    const lunchTab = within(bakery).getByRole('tab', { name: /Lunch · 12:00/ });
    expect(lunchTab).toHaveAttribute('aria-selected', 'true');
    expect(within(lunchTab).getByText('Indicative')).toBeInTheDocument();
    const breakfastTab = within(bakery).getByRole('tab', { name: /Breakfast · 08:00/ });
    expect(within(breakfastTab).getByText('Submitted')).toBeInTheDocument();
    expect(within(breakfastTab).queryByText('Indicative')).toBeNull();
    // The default tab's plan is the one shown in the card.
    expect(within(bakery).getByRole('link', { name: 'MFG-PP-LUNCH' })).toBeInTheDocument();
    expect(within(bakery).getByText(/Releases at/)).toBeInTheDocument();
  });

  it('opens the override dialog for an early submit and sends the trimmed reason', async () => {
    vi.mocked(chefProductionService.getProductionQueue).mockResolvedValue(queue([bakeryDepartment()]));
    vi.mocked(chefProductionService.submitProductionPlan).mockResolvedValue({ production_plan: 'MFG-PP-LUNCH', docstatus: 1 });
    const user = userEvent.setup();
    renderPage();
    const bakery = await card('Bakery');
    await user.click(within(bakery).getByRole('button', { name: /Submit plan/ }));
    const dialog = await screen.findByRole('dialog');
    const confirmButton = within(dialog).getByRole('button', { name: 'Submit early' });
    expect(confirmButton).toBeDisabled();
    await user.type(within(dialog).getByLabelText('Override reason'), '  Festival order  ');
    await user.click(confirmButton);
    await waitFor(() => expect(chefProductionService.submitProductionPlan).toHaveBeenCalledWith('MFG-PP-LUNCH', 'Festival order'));
  });

  it('submits a releasable block without asking for an override', async () => {
    vi.mocked(chefProductionService.getProductionQueue).mockResolvedValue(
      queue([bakeryDepartment({ releasable: true, release_reasons: [], indicative: false })]),
    );
    vi.mocked(chefProductionService.submitProductionPlan).mockResolvedValue({ production_plan: 'MFG-PP-LUNCH', docstatus: 1 });
    const user = userEvent.setup();
    renderPage();
    const bakery = await card('Bakery');
    await user.click(within(bakery).getByRole('button', { name: /Submit plan/ }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).queryByLabelText('Override reason')).toBeNull();
    await user.click(within(dialog).getByRole('button', { name: 'Submit plan' }));
    await waitFor(() => expect(chefProductionService.submitProductionPlan).toHaveBeenCalledWith('MFG-PP-LUNCH'));
  });

  it('disables Submit with the server reason when the block cannot be submitted', async () => {
    const reason = 'Previous block plan MFG-PP-BREAKFAST is not submitted.';
    vi.mocked(chefProductionService.getProductionQueue).mockResolvedValue(
      queue([bakeryDepartment({ can_submit: false, releasable: false, release_reasons: [reason] })]),
    );
    renderPage();
    const bakery = await card('Bakery');
    const submit = within(bakery).getByRole('button', { name: /Submit plan/ });
    expect(submit).toBeDisabled();
    expect(submit).toHaveAttribute('title', reason);
    expect(within(bakery).getAllByText(reason).length).toBeGreaterThan(0);
  });

  it('keeps a plain department free of block tabs', async () => {
    renderPage();
    const hot = await card('Hot Kitchen');
    expect(within(hot).queryByRole('tablist')).toBeNull();
    expect(within(hot).getByRole('button', { name: /Submit plan/ })).toBeEnabled();
  });

  it('shows the four summary cards from the server totals, without descriptions', async () => {
    renderPage();
    await card('Hot Kitchen');
    const expectCard = (label: string, value: string) => {
      const element = screen.getByText(label).parentElement as HTMLElement;
      expect(within(element).getByText(value)).toBeInTheDocument();
    };
    expectCard('Items to Prepare', '18');
    expectCard('Total Production Qty', '107');
    expectCard('Material Shortages', '4');
    expectCard('Preparation Progress', '0 / 18');
    expect(screen.queryByText('Items with production required')).toBeNull();
    expect(screen.queryByText('Total quantity to produce')).toBeNull();
    expect(screen.queryByText('Raw materials with insufficient stock')).toBeNull();
    expect(screen.queryByText('Items prepared / items to prepare')).toBeNull();
  });
});
