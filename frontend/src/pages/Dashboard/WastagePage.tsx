import React, { useEffect, useMemo, useState } from 'react';
import {
  Badge,
  Button,
  Card,
  DataTable,
  DataTableColumn,
  DatePicker,
  Drawer,
  DrawerSectionLabel,
  KeyValueRow,
  KpiItemProps,
  KpiStrip,
  Page,
  Section,
  Select,
  Spinner,
  numericCellClass,
} from '@ury/ui';
import { formatCurrency, getLoggedUser, getUserRoles } from '@ury/core';

// Mirrors the identical helper in StockReservationPage.tsx / PaymentTerminalPage.tsx.
const formatDateTime = (value?: string) => {
  if (!value) return '';
  return new Date(value).toLocaleString();
};
import { useBranchContext } from '../../context/BranchContext';
import { DeskLink } from '../../components/DeskLink';
import { departmentStockService, DepartmentOption, WastageRow } from '../../services/departmentStock';
import { __ } from '../../i18n';

/** Roles permitted to view wastage records. Mirrors
 * `DEPARTMENT_STOCK_ALLOWED_ROLES` in `DepartmentStockPage.tsx`, since
 * `URY Wastage` shares its permission model with the department
 * stock/issue authorization screens. */
export const WASTAGE_ALLOWED_ROLES = ['Production Manager', 'Stock Manager', 'System Manager', 'URY Manager'];

/** Roles permitted to approve/reject a captured wastage record. Mirrors
 * `ury.ury.api.ury_wastage.APPROVE_ROLES`. */
const APPROVE_ROLES = ['Stock Manager', 'System Manager', 'URY Manager'];

const getDefaultFromDate = () => {
  const d = new Date();
  d.setDate(d.getDate() - 7);
  return d.toISOString().slice(0, 10);
};

const getToday = () => new Date().toISOString().slice(0, 10);

const formatQty = (value: number) => (Number.isInteger(value) ? String(value) : value.toFixed(2));


interface WastageRoleGateProps {
  children: React.ReactNode;
}

/** Isolated role gate for this screen, matching `DepartmentStockRoleGate`'s
 * pattern: distinct from the app-wide `RoleGuard` (which only recognizes the
 * `URY Manager` role). */
export const WastageRoleGate: React.FC<WastageRoleGateProps> = ({ children }) => {
  const [status, setStatus] = useState<'loading' | 'allowed' | 'denied'>('loading');

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const userId = await getLoggedUser();
        if (!userId) {
          if (!cancelled) setStatus('denied');
          return;
        }
        const { roles } = await getUserRoles(userId);
        const allowed = (roles || []).some((role) => WASTAGE_ALLOWED_ROLES.includes(role));
        if (!cancelled) setStatus(allowed ? 'allowed' : 'denied');
      } catch (e) {
        console.error('Failed to check wastage access role', e);
        if (!cancelled) setStatus('denied');
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  if (status === 'loading') {
    return (
      <div className="flex items-center justify-center py-16" data-testid="wastage-role-loading">
        <Spinner className="h-8 w-8 text-primary" />
      </div>
    );
  }

  if (status === 'denied') {
    return (
      <Card className="w-full max-w-md p-6 text-center" data-testid="wastage-access-denied">
        <h2 className="mb-2 text-lg font-semibold text-foreground">{__('Access Denied')}</h2>
        <p className="text-muted-foreground">
          {__('You need the Production Manager, Stock Manager, URY Manager, or System Manager role to view this section.')}
        </p>
      </Card>
    );
  }

  return <>{children}</>;
};

const statusBadgeVariant = (status: string): 'success' | 'danger' | 'pending' | 'secondary' => {
  if (status === 'Authorized') return 'success';
  if (status === 'Rejected') return 'danger';
  if (status === 'Draft') return 'pending';
  return 'secondary';
};

const WastageContent: React.FC = () => {
  const { activeBranchId } = useBranchContext();
  const [department, setDepartment] = useState('');
  const [fromDate, setFromDate] = useState(getDefaultFromDate);
  const [toDate, setToDate] = useState(getToday);
  const [departmentOptions, setDepartmentOptions] = useState<DepartmentOption[]>([]);
  const [wastageRows, setWastageRows] = useState<WastageRow[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [userRoles, setUserRoles] = useState<string[]>([]);
  const [refreshToken, setRefreshToken] = useState(0);
  const [selectedRow, setSelectedRow] = useState<WastageRow | null>(null);
  const [drawerAction, setDrawerAction] = useState<'approve' | 'reject' | null>(null);
  const [drawerActionBusy, setDrawerActionBusy] = useState(false);

  const canApprove = userRoles.some((role) => APPROVE_ROLES.includes(role));

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const userId = await getLoggedUser();
        if (!userId) return;
        const { roles } = await getUserRoles(userId);
        if (!cancelled) setUserRoles(roles || []);
      } catch (e) {
        console.error('Failed to load wastage user roles', e);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    if (!activeBranchId || activeBranchId === 'all') {
      setDepartmentOptions([]);
      return;
    }
    departmentStockService
      .listDepartments(activeBranchId)
      .then((rows) => {
        if (!cancelled) setDepartmentOptions(rows);
      })
      .catch(() => {
        if (!cancelled) setDepartmentOptions([]);
      });
    return () => {
      cancelled = true;
    };
  }, [activeBranchId]);

  useEffect(() => {
    if (!activeBranchId || activeBranchId === 'all') {
      setWastageRows([]);
      return;
    }

    let cancelled = false;
    setLoading(true);
    setError(null);

    (async () => {
      try {
        const rows = await departmentStockService.listWastage({
          branch: activeBranchId,
          department,
          from_date: fromDate,
          to_date: toDate,
        });
        if (!cancelled) setWastageRows(rows);
      } catch {
        if (!cancelled) {
          setWastageRows([]);
          setError(__('Unable to load wastage data.'));
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [activeBranchId, department, fromDate, toDate, refreshToken]);

  const refresh = () => {
    setRefreshToken((token) => token + 1);
  };

  const closeDrawer = () => {
    setSelectedRow(null);
    setDrawerAction(null);
    setDrawerActionBusy(false);
  };

  const openDrawer = (row: WastageRow) => {
    setDrawerAction(null);
    setSelectedRow(row);
  };

  const handleDrawerConfirm = async () => {
    if (!selectedRow || !drawerAction) return;
    setActionError(null);
    setDrawerActionBusy(true);
    try {
      if (drawerAction === 'approve') {
        await departmentStockService.approveWastage(selectedRow.name);
      } else {
        await departmentStockService.rejectWastage(selectedRow.name);
      }
      closeDrawer();
      refresh();
    } catch {
      setActionError(
        drawerAction === 'approve' ? __('Unable to approve this wastage record.') : __('Unable to reject this wastage record.')
      );
      setDrawerActionBusy(false);
    }
  };

  const departmentName = (dept: string) =>
    departmentOptions.find((d) => d.name === dept)?.department_name || dept;

  /**
   * KPI figures computed strictly from `listWastage()`'s real rows. The
   * `URY Wastage` backend list endpoint
   * (`ury.ury.api.ury_wastage.list_wastage`) does not return `stock_uom` or
   * `issue_authorization`, so those can't drive a KPI. It does now return
   * `reason_category`, `captured_on`/`approved_on` (timestamps), and
   * `captured_by`/`approved_by` (in place of `owner`), but a cause
   * breakdown / time-series KPI is not yet computed from them -- they are
   * shown in the detail drawer only. So "highest department" below uses
   * what's used today: department is present. A "% of sales" stat was also
   * considered per the task brief, but no real daily sales figure is
   * available from any existing service in this frontend (there is no
   * `uryDashboardService` module), so it is omitted too.
   */
  const kpis = useMemo<KpiItemProps[]>(() => {
    const totalValue = wastageRows.reduce((sum, row) => sum + (row.valuation_amount ?? 0), 0);
    const entryCount = wastageRows.length;

    const byDepartment = new Map<string, number>();
    for (const row of wastageRows) {
      const key = row.department || __('Unknown');
      byDepartment.set(key, (byDepartment.get(key) ?? 0) + (row.valuation_amount ?? 0));
    }
    let highestDepartment: { name: string; value: number } | null = null;
    for (const [name, value] of byDepartment) {
      if (!highestDepartment || value > highestDepartment.value) {
        highestDepartment = { name, value };
      }
    }

    const items: KpiItemProps[] = [
      {
        label: __('Total Wastage Value'),
        value: formatCurrency(totalValue),
        tone: 'danger',
      },
      {
        label: __('Entries'),
        value: entryCount,
        tone: 'default',
      },
      {
        label: __('Highest Department'),
        value: highestDepartment ? highestDepartment.name : __('N/A'),
        hint: highestDepartment ? formatCurrency(highestDepartment.value) : undefined,
        tone: 'warning',
      },
    ];
    return items;
  }, [wastageRows]);

  const columns: DataTableColumn<WastageRow>[] = [
    {
      key: 'component_item',
      header: __('Item'),
      render: (row) => <span className="font-medium text-foreground">{row.component_item}</span>,
    },
    {
      key: 'department',
      header: __('Department'),
      render: (row) => departmentName(row.department),
    },
    {
      key: 'wasted_qty',
      header: __('Qty'),
      align: 'right',
      render: (row) => <span className={numericCellClass}>{formatQty(row.wasted_qty)}</span>,
    },
    {
      key: 'status',
      header: __('Status'),
      render: (row) => <Badge variant={statusBadgeVariant(row.status)}>{row.status}</Badge>,
    },
    {
      key: 'valuation_amount',
      header: __('Value'),
      align: 'right',
      render: (row) => (
        <span className={numericCellClass}>
          {row.valuation_amount !== undefined ? formatCurrency(row.valuation_amount) : '-'}
        </span>
      ),
    },
  ];

  return (
    <Page>
      <div className="-mx-page-x -mt-page-top border-b border-border px-page-x pb-4 pt-page-top">
        <h1 className="text-xl font-semibold text-foreground">{__('Wastage')}</h1>
        <p className="mt-1 text-sm text-text-tertiary">
          {__('Read-only view of captured wastage entries and their approval status for a branch and date range.')}
        </p>

        <div className="mt-4 flex flex-col gap-3 sm:flex-row sm:items-center">
          <label className="flex flex-col text-xs font-medium text-muted-foreground">
            {__('Department')}
            <Select
              aria-label={__('Department')}
              value={department}
              onChange={(event) => setDepartment(event.target.value)}
              className="mt-1"
            >
              <option value="">{__('All departments')}</option>
              {departmentOptions.map((dept) => (
                <option key={dept.name} value={dept.name}>
                  {dept.department_name}
                </option>
              ))}
            </Select>
          </label>
          <label className="flex flex-col text-xs font-medium text-muted-foreground">
            {__('From')}
            <DatePicker
              id="from-date"
              aria-label={__('From date')}
              value={fromDate}
              onChange={(_id, next) => setFromDate(next)}
              className="mt-1 w-[150px]"
            />
          </label>
          <label className="flex flex-col text-xs font-medium text-muted-foreground">
            {__('To')}
            <DatePicker
              id="to-date"
              aria-label={__('To date')}
              value={toDate}
              onChange={(_id, next) => setToDate(next)}
              className="mt-1 w-[150px]"
            />
          </label>
        </div>
      </div>

      {!activeBranchId || activeBranchId === 'all' ? (
        <Section>
          <Card className="p-10 text-center text-sm text-text-tertiary">{__('Select a branch to view wastage data.')}</Card>
        </Section>
      ) : (
        <Section>
          <KpiStrip items={kpis} />

          {actionError && <Card className="border-destructive-tint-border bg-destructive-tint p-4 text-sm text-destructive">{actionError}</Card>}

          {error ? (
            <Card className="border-destructive-tint-border bg-destructive-tint p-6 text-sm text-destructive">{error}</Card>
          ) : (
            <DataTable
              columns={columns}
              rows={wastageRows}
              isLoading={loading}
              emptyMessage={__('No wastage records found for this branch, department, and date range.')}
              onRowClick={openDrawer}
            />
          )}
        </Section>
      )}

      <Drawer
        open={selectedRow !== null}
        onClose={closeDrawer}
        title={selectedRow ? selectedRow.component_item : __('Wastage entry')}
        footer={
          selectedRow && canApprove && selectedRow.status === 'Draft' ? (
            drawerAction ? (
              <>
                <span className="me-auto self-center text-xs text-muted-foreground">
                  {drawerAction === 'approve' ? __('Approve this entry?') : __('Reject this entry?')}
                </span>
                <Button type="button" variant="outline" onClick={() => setDrawerAction(null)} disabled={drawerActionBusy}>
                  {__('Cancel')}
                </Button>
                <Button type="button" onClick={handleDrawerConfirm} disabled={drawerActionBusy}>
                  {__('Confirm')}
                </Button>
              </>
            ) : (
              <>
                <Button type="button" variant="outline" onClick={() => setDrawerAction('reject')}>
                  {__('Reject')}
                </Button>
                <Button type="button" onClick={() => setDrawerAction('approve')}>
                  {__('Approve')}
                </Button>
              </>
            )
          ) : undefined
        }
      >
        {selectedRow && (
          <>
            <DrawerSectionLabel>{__('Details')}</DrawerSectionLabel>
            <KeyValueRow label={__('Item')} value={selectedRow.component_item} />
            <KeyValueRow label={__('Department')} value={departmentName(selectedRow.department)} />
            <KeyValueRow label={__('Wasted qty')} value={formatQty(selectedRow.wasted_qty)} />
            <KeyValueRow
              label={__('Status')}
              value={<Badge variant={statusBadgeVariant(selectedRow.status)}>{selectedRow.status}</Badge>}
            />
            {selectedRow.branch !== undefined && <KeyValueRow label={__('Branch')} value={selectedRow.branch} />}
            {selectedRow.company !== undefined && <KeyValueRow label={__('Company')} value={selectedRow.company} />}
            {selectedRow.valuation_rate !== undefined && (
              <KeyValueRow label={__('Valuation rate')} value={formatCurrency(selectedRow.valuation_rate)} />
            )}
            {selectedRow.valuation_amount !== undefined && (
              <KeyValueRow label={__('Valuation amount')} value={formatCurrency(selectedRow.valuation_amount)} />
            )}
            {(selectedRow.reason_category || selectedRow.reason_notes) && (
              <>
                <DrawerSectionLabel>{__('Reason')}</DrawerSectionLabel>
                {selectedRow.reason_category !== undefined && (
                  <KeyValueRow label={__('Reason category')} value={selectedRow.reason_category} />
                )}
                {selectedRow.reason_notes !== undefined && (
                  <KeyValueRow label={__('Reason notes')} value={selectedRow.reason_notes} />
                )}
              </>
            )}
            {(selectedRow.captured_by || selectedRow.approved_by) && (
              <>
                <DrawerSectionLabel>{__('Audit')}</DrawerSectionLabel>
                {selectedRow.captured_by !== undefined && (
                  <KeyValueRow label={__('Captured by')} value={selectedRow.captured_by} />
                )}
                {selectedRow.captured_on !== undefined && (
                  <KeyValueRow label={__('Captured on')} value={formatDateTime(selectedRow.captured_on)} />
                )}
                {selectedRow.approved_by !== undefined && (
                  <KeyValueRow label={__('Approved by')} value={selectedRow.approved_by} />
                )}
                {selectedRow.approved_on !== undefined && (
                  <KeyValueRow label={__('Approved on')} value={formatDateTime(selectedRow.approved_on)} />
                )}
              </>
            )}
            {/* This screen only ever approves/rejects; editing a wastage
                record's fields still happens in the desk. Rendered only for
                users whose desk permissions actually allow opening it. */}
            <div className="pt-3">
              <DeskLink doctype="URY Wastage" name={selectedRow.name} label={__('Open in Desk')} />
            </div>
          </>
        )}
      </Drawer>
    </Page>
  );
};

export const WastagePage: React.FC = () => (
  <WastageRoleGate>
    <WastageContent />
  </WastageRoleGate>
);

export default WastagePage;
