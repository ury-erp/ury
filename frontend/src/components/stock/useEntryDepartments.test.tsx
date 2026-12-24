import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, renderHook, waitFor } from '@testing-library/react';
import { useEntryDepartments } from './useEntryDepartments';
import { DepartmentAccess, departmentStockEntryService } from '../../services/departmentStockEntry';

const branch = vi.hoisted(() => ({ activeBranchId: 'B1', setActiveBranchId: vi.fn() }));
const company = vi.hoisted(() => ({ activeCompanyId: 'C1', setActiveCompanyId: vi.fn() }));
vi.mock('../../context/CompanyContext', () => ({ useCompanyContext: () => company }));
vi.mock('../../context/BranchContext', () => ({ useBranchContext: () => branch }));
vi.mock('../../services/departmentStockEntry', () => ({ departmentStockEntryService: { getDepartments: vi.fn() } }));
vi.mock('@ury/core', () => ({ parseFrappeError: (_err: unknown, fallback: string) => fallback }));

const department = (name: string, branchName: string) => ({
  name,
  department_name: name,
  branch: branchName,
  company: 'C1',
  warehouse: 'W',
});
const load = async (restricted: boolean, departments: DepartmentAccess['departments']) => {
  vi.mocked(departmentStockEntryService.getDepartments).mockResolvedValue({
    restricted,
    departments,
    permissions: {} as DepartmentAccess['permissions'],
  });
  const view = renderHook(() => useEntryDepartments());
  await waitFor(() => expect(departmentStockEntryService.getDepartments).toHaveBeenCalled());
  await act(async () => undefined);
  return view;
};

describe('useEntryDepartments', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    branch.activeBranchId = 'B1';
    company.activeCompanyId = 'C1';
  });
  afterEach(cleanup);

  it('preselects the only department of a department head', async () => {
    const { result } = await load(true, [department('Bar', 'B1')]);
    expect(result.current.department).toBe('Bar');
  });

  it('starts a manager on all departments of the branch', async () => {
    const { result } = await load(false, [department('Bar', 'B1'), department('Kitchen', 'B2')]);
    expect(result.current.department).toBe('');
    expect(result.current.departments.map((row) => row.name)).toEqual(['Bar']);
  });

  it('moves a department head to the branch of their department', async () => {
    branch.activeBranchId = 'B2';
    const { result } = await load(true, [department('Bar', 'B1')]);
    expect(branch.setActiveBranchId).toHaveBeenCalledWith('B1');
    expect(result.current.isLoading).toBe(true);
  });

  it('moves the company too when it is not the one of the department', async () => {
    company.activeCompanyId = 'C2';
    await load(true, [department('Bar', 'B1')]);
    expect(company.setActiveCompanyId).toHaveBeenCalledWith('C1');
    expect(branch.setActiveBranchId).not.toHaveBeenCalled();
  });

  it('never moves a manager', async () => {
    company.activeCompanyId = 'C2';
    branch.activeBranchId = 'B2';
    await load(false, [department('Bar', 'B1')]);
    expect(company.setActiveCompanyId).not.toHaveBeenCalled();
    expect(branch.setActiveBranchId).not.toHaveBeenCalled();
  });

  it('reports a department head without a department', async () => {
    const { result } = await load(true, []);
    expect(result.current.hasNoDepartment).toBe(true);
    expect(branch.setActiveBranchId).not.toHaveBeenCalled();
  });
});
