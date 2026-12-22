import { useEffect, useMemo, useState } from 'react';
import { parseFrappeError } from '@ury/core';
import { useBranchContext } from '../../context/BranchContext';
import { DepartmentAccess, departmentStockEntryService } from '../../services/departmentStockEntry';
import { __ } from '../../i18n';

/** Departments of the active branch and the page's department filter.
 *
 * A department head whose departments are all in another branch is moved to
 * that branch, because the branch picker lists every branch. */
export function useEntryDepartments() {
  const { activeBranchId, setActiveBranchId } = useBranchContext();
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
  const homeBranch = restricted && departments.length === 0 ? access?.departments[0]?.branch : undefined;

  useEffect(() => {
    if (homeBranch) setActiveBranchId(homeBranch);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the setter is recreated on every render
  }, [homeBranch]);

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
    isLoading: (!access && !error) || Boolean(homeBranch),
    error,
  };
}
