import { useEffect, useMemo, useState } from 'react';
import { parseFrappeError } from '@ury/core';
import { useBranchContext } from '../../context/BranchContext';
import { useCompanyContext } from '../../context/CompanyContext';
import { DepartmentAccess, departmentStockEntryService } from '../../services/departmentStockEntry';
import { __ } from '../../i18n';

/** Departments of the active branch and the page's department filter.
 *
 * A department head whose departments are all in another branch is moved to
 * that branch, because the branch picker lists every branch. The company moves
 * with it: it decides the currency and which branches the header lists. */
export function useEntryDepartments() {
  const { activeBranchId, setActiveBranchId } = useBranchContext();
  const { activeCompanyId, setActiveCompanyId } = useCompanyContext();
  const [access, setAccess] = useState<DepartmentAccess | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState('');

  useEffect(() => {
    let cancelled = false;
    departmentStockEntryService
      .getDepartments()
      .then((result) => {
        if (!cancelled) setAccess(result);
      })
      .catch((err) => {
        if (!cancelled) setError(parseFrappeError(err, __('Unable to load departments.')));
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const departments = useMemo(
    () => (access?.departments ?? []).filter((department) => department.branch === activeBranchId),
    [access, activeBranchId]
  );
  const restricted = access?.restricted ?? false;
  const home = restricted ? (departments[0] ?? access?.departments[0]) : undefined;
  const movesBranch = Boolean(home && home.branch !== activeBranchId);
  const movesCompany = Boolean(home && activeCompanyId !== 'all' && home.company !== activeCompanyId);

  useEffect(() => {
    if (!home) return;
    if (movesCompany) setActiveCompanyId(home.company);
    if (movesBranch) setActiveBranchId(home.branch);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the setters are recreated on every render
  }, [home, movesBranch, movesCompany]);

  // Derived, so switching branch can never leave another branch's department selected.
  let department = departments.some((row) => row.name === selected) ? selected : '';
  if (!department && restricted && departments.length === 1) department = departments[0].name;

  return {
    branch: activeBranchId && activeBranchId !== 'all' ? activeBranchId : '',
    departments,
    department,
    setDepartment: setSelected,
    restricted,
    permissions: access?.permissions,
    hasNoDepartment: restricted && access?.departments.length === 0,
    isLoading: (!access && !error) || movesBranch || movesCompany,
    error,
  };
}
