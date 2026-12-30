import React, { useEffect, useMemo, useState } from 'react';
import {
  Badge,
  Button,
  Card,
  DataTable,
  DataTableColumn,
  Drawer,
  DrawerSectionLabel,
  KeyValueRow,
  KpiItemProps,
  KpiStrip,
  Page,
  Section,
  numericCellClass,
  showToast,
} from '@ury/ui';
import { formatCurrency, parseFrappeError } from '@ury/core';

// Mirrors the identical helper in StockReservationPage.tsx / PaymentTerminalPage.tsx.
const formatDateTime = (value?: string) => {
  if (!value) return '';
  return new Date(value).toLocaleString();
};
import { useAuth } from '../../store/useAuth';
import { DeskLink } from '../../components/DeskLink';
import { DepartmentEntryDrawer, EntryDraft } from '../../components/stock/DepartmentEntryDrawer';
import { StockEntryFilters } from '../../components/stock/StockEntryFilters';
import { localToday, localWeekAgo } from '../../components/stock/entryDates';
import { formatQty } from '../../components/stock/entryQuantities';
import { useEntryDepartments } from '../../components/stock/useEntryDepartments';
import { departmentStockService, WastageRow } from '../../services/departmentStock';
import { WASTAGE_DOCTYPE, departmentStockEntryService } from '../../services/departmentStockEntry';
import { __ } from '../../i18n';

/** Roles permitted to approve/reject a captured wastage record. Mirrors
 * `ury.ury.api.ury_wastage.APPROVE_ROLES`. */
const APPROVE_ROLES = ['URY Manager', 'Stock Manager', 'System Manager'];

/** Each drawer action asks for a second click. */
type DrawerAction = 'approve' | 'reject' | 'submit' | 'cancel';

const drawerActionText: Record<DrawerAction, { question: string; confirm: string; failure: string }> = {
  approve: {
    question: __('Approve this entry?'),
    confirm: __('Confirm'),
    failure: __('Unable to approve this wastage record.'),
  },
  reject: {
    question: __('Reject this entry?'),
    confirm: __('Confirm'),
    failure: __('Unable to reject this wastage record.'),
  },
  submit: {
    question: __('Submit and write off the stock?'),
    confirm: __('Confirm'),
    failure: __('Unable to submit this wastage record.'),
  },
  cancel: {
    question: __('Cancel this entry and return its stock?'),
    confirm: __('Confirm cancel'),
    failure: __('Unable to cancel this wastage record.'),
  },
};

const wastageStatus = (row: WastageRow) => (row.docstatus === 2 ? 'Cancelled' : row.status);

/** Rejected and cancelled entries did not use any stock. */
const countsAsWastage = (row: WastageRow) => !['Rejected', 'Cancelled'].includes(wastageStatus(row));

const statusBadgeVariant = (status: string): 'success' | 'danger' | 'pending' | 'secondary' => {
  if (status === 'Submitted') return 'success';
  if (status === 'Rejected') return 'danger';
  if (status === 'Draft') return 'pending';
  return 'secondary';
};

export const WastagePage: React.FC = () => {
  const {
    branch,
    departments,
    department,
    setDepartment,
    permissions,
    hasNoDepartment,
    isLoading: isLoadingDepartments,
    error: departmentError,
  } = useEntryDepartments();
  const { roles } = useAuth();
  const [fromDate, setFromDate] = useState(localWeekAgo);
  const [toDate, setToDate] = useState(localToday);
  const [wastageRows, setWastageRows] = useState<WastageRow[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [refreshToken, setRefreshToken] = useState(0);
  const [selectedRow, setSelectedRow] = useState<WastageRow | null>(null);
  const [drawerAction, setDrawerAction] = useState<DrawerAction | null>(null);
  const [drawerActionBusy, setDrawerActionBusy] = useState(false);
  const [form, setForm] = useState<{ draft?: EntryDraft } | null>(null);

  const allowed = permissions?.[WASTAGE_DOCTYPE];
  const canApprove = roles.some((role) => APPROVE_ROLES.includes(role));

  useEffect(() => {
    if (isLoadingDepartments || !branch) {
      setWastageRows([]);
      return;
    }

    let cancelled = false;
    setLoading(true);
    setError(null);

    (async () => {
      try {
        const rows = await departmentStockService.listWastage({
          branch,
          department,
          from_date: fromDate,
          to_date: toDate,
        });
        if (!cancelled) setWastageRows(rows);
      } catch (err) {
        if (!cancelled) {
          setWastageRows([]);
          setError(parseFrappeError(err, __('Unable to load wastage data.')));
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [branch, department, fromDate, toDate, isLoadingDepartments, refreshToken]);

  const refresh = () => {
    setRefreshToken((token) => token + 1);
  };

  const closeDrawer = () => {
    setSelectedRow(null);
    setDrawerAction(null);
    setDrawerActionBusy(false);
  };

  const openDrawer = (row: WastageRow) => {
    setActionError(null);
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
      } else if (drawerAction === 'reject') {
        await departmentStockService.rejectWastage(selectedRow.name);
      } else if (drawerAction === 'submit') {
        await departmentStockService.submitWastage(selectedRow.name);
      } else {
        await departmentStockEntryService.cancelEntry(WASTAGE_DOCTYPE, selectedRow.name);
        showToast.success(__('{0} cancelled. Its stock was returned.', [selectedRow.name]));
      }
      closeDrawer();
      refresh();
    } catch (err) {
      setActionError(parseFrappeError(err, drawerActionText[drawerAction].failure));
      setDrawerAction(null);
      setDrawerActionBusy(false);
    }
  };

  // Entries made from an issue authorization or a cancelled KOT keep the
  // quantities of that source, so only manual drafts are editable.
  const canEditSelected = Boolean(
    selectedRow &&
      selectedRow.docstatus === 0 &&
      selectedRow.status === 'Draft' &&
      selectedRow.wastage_source === 'Physical Audit' &&
      !selectedRow.issue_authorization &&
      allowed?.create &&
      departments.some((dept) => dept.name === selectedRow.department)
  );

  const editSelected = () => {
    if (!selectedRow) return;
    setForm({
      draft: {
        name: selectedRow.name,
        department: selectedRow.department,
        // The list has one row per item of the same entry.
        items: wastageRows
          .filter((row) => row.name === selectedRow.name && row.component_item)
          .map((row) => ({ item_code: row.component_item, qty: row.wasted_qty })),
        reasonCategory: selectedRow.reason_category,
        reasonNotes: selectedRow.reason_notes,
      },
    });
    closeDrawer();
  };

  const departmentName = (dept: string) =>
    departments.find((d) => d.name === dept)?.department_name || dept;

  /** Totals of the listed rows, leaving out entries that used no stock. */
  const kpis = useMemo<KpiItemProps[]>(() => {
    const countedRows = wastageRows.filter(countsAsWastage);
    const totalValue = countedRows.reduce((sum, row) => sum + (row.valuation_amount ?? 0), 0);
    const entryCount = new Set(countedRows.map((row) => row.name)).size;

    const byDepartment = new Map<string, number>();
    for (const row of countedRows) {
      const key = departmentName(row.department) || __('Unknown');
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
    // eslint-disable-next-line react-hooks/exhaustive-deps -- departmentName only reads departments
  }, [wastageRows, departments]);

  const columns: DataTableColumn<WastageRow>[] = [
    {
      key: 'component_item',
      header: __('Item'),
      render: (row) => <span className="font-medium text-foreground">{row.component_item_name || row.component_item}</span>,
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
      render: (row) => <Badge variant={statusBadgeVariant(wastageStatus(row))}>{__(wastageStatus(row))}</Badge>,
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

  const notice = departmentError
    ? departmentError
    : hasNoDepartment
      ? __('No department is assigned to you. Contact your manager.')
      : !isLoadingDepartments && !branch
        ? __('Select a branch to view wastage data.')
        : null;

  const isOpenDraft = selectedRow?.docstatus === 0 && selectedRow.status === 'Draft';
  let footer: React.ReactNode;
  if (drawerAction) {
    footer = (
      <>
        <span className="me-auto self-center text-xs text-muted-foreground">
          {drawerActionText[drawerAction].question}
        </span>
        <Button type="button" variant="outline" onClick={() => setDrawerAction(null)} disabled={drawerActionBusy}>
          {__('Back')}
        </Button>
        <Button type="button" onClick={handleDrawerConfirm} disabled={drawerActionBusy}>
          {drawerActionText[drawerAction].confirm}
        </Button>
      </>
    );
  } else if (isOpenDraft && (canApprove || canEditSelected)) {
    footer = (
      <>
        {canApprove && (
          <Button type="button" variant="outline" onClick={() => setDrawerAction('reject')}>
            {__('Reject')}
          </Button>
        )}
        {canEditSelected && (
          <Button type="button" variant={canApprove ? 'outline' : 'default'} onClick={editSelected}>
            {__('Edit')}
          </Button>
        )}
        {canApprove && (
          <Button type="button" onClick={() => setDrawerAction('approve')}>
            {__('Approve')}
          </Button>
        )}
      </>
    );
  } else if (selectedRow?.docstatus === 0 && selectedRow.status === 'Approved' && canApprove) {
    footer = (
      <Button type="button" onClick={() => setDrawerAction('submit')}>
        {__('Submit')}
      </Button>
    );
  } else if (selectedRow?.docstatus === 1 && allowed?.cancel) {
    footer = (
      <Button type="button" variant="outline" onClick={() => setDrawerAction('cancel')}>
        {__('Cancel entry')}
      </Button>
    );
  }

  return (
    <Page>
      <div className="-mx-page-x -mt-page-top border-b border-border px-page-x pb-4 pt-page-top">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h1 className="text-xl font-semibold text-foreground">{__('Wastage')}</h1>
            <p className="mt-1 text-sm text-text-tertiary">
              {__('Record wasted items for a department. An entry is approved, then submitted to take it out of stock.')}
            </p>
          </div>
          {!notice && !isLoadingDepartments && allowed?.create && (
            <Button type="button" onClick={() => setForm({})} disabled={departments.length === 0}>
              {__('Add Wastage')}
            </Button>
          )}
        </div>
        <StockEntryFilters
          departments={departments}
          department={department}
          onDepartmentChange={setDepartment}
          fromDate={fromDate}
          onFromDateChange={setFromDate}
          toDate={toDate}
          onToDateChange={setToDate}
        />
      </div>

      {notice ? (
        <Section>
          <Card className="p-10 text-center text-sm text-text-tertiary">{notice}</Card>
        </Section>
      ) : (
        <Section>
          <KpiStrip items={kpis} />

          {error ? (
            <Card className="border-destructive-tint-border bg-destructive-tint p-6 text-sm text-destructive">{error}</Card>
          ) : (
            <DataTable
              columns={columns}
              rows={wastageRows}
              isLoading={loading || isLoadingDepartments}
              emptyMessage={__('No wastage records found for this branch, department, and date range.')}
              onRowClick={openDrawer}
            />
          )}
        </Section>
      )}

      <Drawer
        open={selectedRow !== null}
        onClose={closeDrawer}
        title={
          selectedRow ? selectedRow.component_item_name || selectedRow.component_item : __('Wastage entry')
        }
        footer={footer}
      >
        {actionError && (
          <Card
            role="alert"
            className="mb-3 whitespace-pre-line border-destructive-tint-border bg-destructive-tint p-3 text-sm text-destructive"
          >
            {actionError}
          </Card>
        )}
        {selectedRow && (
          <>
            <DrawerSectionLabel>{__('Details')}</DrawerSectionLabel>
            <KeyValueRow label={__('Entry')} value={selectedRow.name} />
            <KeyValueRow label={__('Item')} value={selectedRow.component_item} />
            <KeyValueRow label={__('Department')} value={departmentName(selectedRow.department)} />
            <KeyValueRow label={__('Wasted qty')} value={formatQty(selectedRow.wasted_qty)} />
            <KeyValueRow
              label={__('Status')}
              value={<Badge variant={statusBadgeVariant(wastageStatus(selectedRow))}>{__(wastageStatus(selectedRow))}</Badge>}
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
            <div className="pt-3">
              <DeskLink doctype="URY Wastage" name={selectedRow.name} label={__('Open in Desk')} />
            </div>
          </>
        )}
      </Drawer>

      {form && (
        <DepartmentEntryDrawer
          kind="wastage"
          departments={departments}
          initialDepartment={department}
          draft={form.draft}
          onClose={() => setForm(null)}
          onSaved={() => {
            setForm(null);
            refresh();
          }}
        />
      )}
    </Page>
  );
};

export default WastagePage;
