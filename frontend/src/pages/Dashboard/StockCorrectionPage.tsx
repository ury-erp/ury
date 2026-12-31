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
  Spinner,
  messageToPlainText,
  numericCellClass,
  showToast,
} from '@ury/ui';
import { formatCurrency, normalizeFrappeTime, parseFrappeError } from '@ury/core';
import { DeskLink } from '../../components/DeskLink';
import { DepartmentEntryDrawer, EntryDraft } from '../../components/stock/DepartmentEntryDrawer';
import { StockEntryFilters } from '../../components/stock/StockEntryFilters';
import { localToday, localWeekAgo } from '../../components/stock/entryDates';
import { formatQty } from '../../components/stock/entryQuantities';
import { useEntryDepartments } from '../../components/stock/useEntryDepartments';
import {
  CORRECTION_DOCTYPE,
  StockCorrectionDoc,
  StockCorrectionRow,
  departmentStockEntryService,
} from '../../services/departmentStockEntry';
import { __ } from '../../i18n';

const correctionStatus = (row: { docstatus: number; status: string }) =>
  row.docstatus === 2 ? 'Cancelled' : row.status || 'Draft';

const statusVariant = (status: string): 'success' | 'danger' | 'pending' | 'secondary' => {
  if (status === 'Submitted') return 'success';
  if (status === 'Failed') return 'danger';
  if (status === 'Draft' || status === 'Queued') return 'pending';
  return 'secondary';
};

const toDraft = (doc: StockCorrectionDoc): EntryDraft => ({
  name: doc.name,
  department: doc.department ?? '',
  correctionType: doc.correction_type,
  items: doc.items.map(({ item_code, qty }) => ({ item_code, qty })),
  ...(doc.edit_posting_date
    ? { postingDate: doc.posting_date, postingTime: normalizeFrappeTime(doc.posting_time) }
    : {}),
});

type CorrectionItem = StockCorrectionDoc['items'][number];

const itemColumns: DataTableColumn<CorrectionItem>[] = [
  { key: 'item_name', header: __('Item'), render: (row) => row.item_name || row.item_code },
  { key: 'current_qty', header: __('Before'), align: 'right', render: (row) => formatQty(row.current_qty) },
  { key: 'qty', header: __('Counted'), align: 'right', render: (row) => formatQty(row.qty) },
  {
    key: 'quantity_difference',
    header: __('Difference'),
    align: 'right',
    render: (row) => formatQty(row.quantity_difference),
  },
  {
    key: 'amount_difference',
    header: __('Value'),
    align: 'right',
    render: (row) => formatCurrency(row.amount_difference ?? 0),
  },
];

export const StockCorrectionPage: React.FC = () => {
  const { branch, departments, department, setDepartment, permissions, hasNoDepartment, isLoading, error } =
    useEntryDepartments();
  const [fromDate, setFromDate] = useState(localWeekAgo);
  const [toDate, setToDate] = useState(localToday);
  const [rows, setRows] = useState<StockCorrectionRow[]>([]);
  const [isLoadingRows, setIsLoadingRows] = useState(false);
  const [listError, setListError] = useState<string | null>(null);
  const [refreshToken, setRefreshToken] = useState(0);
  const [selectedName, setSelectedName] = useState<string | null>(null);
  const [doc, setDoc] = useState<StockCorrectionDoc | null>(null);
  const [isConfirmingCancel, setIsConfirmingCancel] = useState(false);
  const [isCancelling, setIsCancelling] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [form, setForm] = useState<{ draft?: EntryDraft } | null>(null);

  const allowed = permissions?.[CORRECTION_DOCTYPE];

  useEffect(() => {
    if (isLoading || !branch) {
      setRows([]);
      return;
    }
    let cancelled = false;
    setIsLoadingRows(true);
    setListError(null);
    departmentStockEntryService
      .listStockCorrections({ branch, department, from_date: fromDate, to_date: toDate })
      .then((result) => {
        if (!cancelled) setRows(result);
      })
      .catch((err) => {
        if (cancelled) return;
        setRows([]);
        setListError(parseFrappeError(err, __('Unable to load stock corrections.')));
      })
      .finally(() => {
        if (!cancelled) setIsLoadingRows(false);
      });
    return () => {
      cancelled = true;
    };
  }, [branch, department, fromDate, toDate, isLoading, refreshToken]);

  useEffect(() => {
    if (!selectedName) return;
    let cancelled = false;
    setDoc(null);
    setActionError(null);
    setIsConfirmingCancel(false);
    departmentStockEntryService
      .getStockCorrection(selectedName)
      .then((result) => {
        if (!cancelled) setDoc(result);
      })
      .catch((err) => {
        if (!cancelled) setActionError(parseFrappeError(err, __('Unable to load this stock correction.')));
      });
    return () => {
      cancelled = true;
    };
  }, [selectedName]);

  const refresh = () => setRefreshToken((token) => token + 1);

  const cancelSelected = async () => {
    if (!doc) return;
    setIsCancelling(true);
    setActionError(null);
    try {
      await departmentStockEntryService.cancelEntry(CORRECTION_DOCTYPE, doc.name);
      showToast.success(__('{0} cancelled. Its stock changes were reversed.', [doc.name]));
      setSelectedName(null);
      refresh();
    } catch (err) {
      setActionError(parseFrappeError(err, __('Unable to cancel this stock correction.')));
      setIsConfirmingCancel(false);
    } finally {
      setIsCancelling(false);
    }
  };

  const departmentName = (name?: string | null) =>
    departments.find((row) => row.name === name)?.department_name || name || '-';

  const kpis = useMemo<KpiItemProps[]>(() => {
    const posted = rows.filter((row) => row.docstatus === 1);
    const net = posted.reduce((sum, row) => sum + (row.amount_difference ?? 0), 0);
    return [
      { label: __('Net Value Difference'), value: formatCurrency(net), tone: net < 0 ? 'danger' : 'default' },
      { label: __('Submitted'), value: posted.length, tone: 'default' },
      { label: __('Drafts'), value: rows.filter((row) => row.docstatus === 0).length, tone: 'warning' },
    ];
  }, [rows]);

  const columns: DataTableColumn<StockCorrectionRow>[] = [
    {
      key: 'name',
      header: __('Correction'),
      render: (row) => <span className="font-medium text-foreground">{row.name}</span>,
    },
    { key: 'posting_date', header: __('Date') },
    { key: 'department', header: __('Department'), render: (row) => departmentName(row.department) },
    {
      key: 'correction_type',
      header: __('Type'),
      render: (row) => (row.correction_type ? __(row.correction_type) : '-'),
    },
    { key: 'item_count', header: __('Items'), align: 'right' },
    {
      key: 'status',
      header: __('Status'),
      render: (row) => (
        <Badge variant={statusVariant(correctionStatus(row))}>{__(correctionStatus(row))}</Badge>
      ),
    },
    {
      key: 'amount_difference',
      header: __('Value difference'),
      align: 'right',
      render: (row) => <span className={numericCellClass}>{formatCurrency(row.amount_difference ?? 0)}</span>,
    },
  ];

  // Drafts made in Desk without a department cannot be edited here.
  const canEdit = Boolean(
    doc && doc.docstatus === 0 && allowed?.create && departments.some((row) => row.name === doc.department)
  );
  const canCancel = Boolean(doc && doc.docstatus === 1 && doc.status !== 'Queued' && allowed?.cancel);

  let footer: React.ReactNode;
  if (canEdit && doc) {
    footer = (
      <Button
        type="button"
        onClick={() => {
          setForm({ draft: toDraft(doc) });
          setSelectedName(null);
        }}
      >
        {__('Edit')}
      </Button>
    );
  } else if (canCancel && isConfirmingCancel) {
    footer = (
      <>
        <span className="me-auto self-center text-xs text-muted-foreground">
          {__('Cancel this correction and reverse its stock changes?')}
        </span>
        <Button type="button" variant="outline" onClick={() => setIsConfirmingCancel(false)} disabled={isCancelling}>
          {__('Keep')}
        </Button>
        <Button type="button" onClick={cancelSelected} disabled={isCancelling}>
          {isCancelling ? __('Cancelling…') : __('Confirm cancel')}
        </Button>
      </>
    );
  } else if (canCancel) {
    footer = (
      <Button type="button" variant="outline" onClick={() => setIsConfirmingCancel(true)}>
        {__('Cancel entry')}
      </Button>
    );
  }

  const notice = error
    ? error
    : hasNoDepartment
      ? __('No department is assigned to you. Contact your manager.')
      : !isLoading && !branch
        ? __('Select a branch to view stock corrections.')
        : null;

  return (
    <Page>
      <div className="-mx-page-x -mt-page-top border-b border-border px-page-x pb-4 pt-page-top">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h1 className="text-xl font-semibold text-foreground">{__('Stock Correction')}</h1>
            <p className="mt-1 text-sm text-text-tertiary">
              {__('Enter counted quantities to bring a department\'s stock in line with what is on the shelf.')}
            </p>
          </div>
          {!notice && !isLoading && (
            <div className="flex gap-2">
              <Button type="button" variant="outline" onClick={refresh}>
                {__('Refresh')}
              </Button>
              {allowed?.create && (
                <Button type="button" onClick={() => setForm({})} disabled={departments.length === 0}>
                  {__('Add Stock Correction')}
                </Button>
              )}
            </div>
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

      <Section>
        {notice ? (
          <Card className="p-10 text-center text-sm text-text-tertiary">{notice}</Card>
        ) : (
          <>
            <KpiStrip items={kpis} />
            {listError ? (
              <Card className="border-destructive-tint-border bg-destructive-tint p-6 text-sm text-destructive">
                {listError}
              </Card>
            ) : (
              <DataTable
                columns={columns}
                rows={rows}
                isLoading={isLoading || isLoadingRows}
                emptyMessage={__('No stock corrections found for this branch, department, and date range.')}
                onRowClick={(row) => setSelectedName(row.name)}
              />
            )}
          </>
        )}
      </Section>

      <Drawer
        open={selectedName !== null}
        onClose={() => setSelectedName(null)}
        title={selectedName ?? ''}
        width="min(640px, 100vw)"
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
        {!doc && !actionError && <Spinner />}
        {doc && (
          <>
            <DrawerSectionLabel>{__('Details')}</DrawerSectionLabel>
            <KeyValueRow
              label={__('Status')}
              value={
                <Badge variant={statusVariant(correctionStatus(doc))}>{__(correctionStatus(doc))}</Badge>
              }
            />
            <KeyValueRow label={__('Department')} value={departmentName(doc.department)} />
            <KeyValueRow label={__('Type')} value={doc.correction_type ? __(doc.correction_type) : '-'} />
            <KeyValueRow label={__('Warehouse')} value={doc.set_warehouse || '-'} />
            <KeyValueRow
              label={__('Posting date')}
              value={`${doc.posting_date} ${normalizeFrappeTime(doc.posting_time)}`}
            />
            <KeyValueRow label={__('Created by')} value={doc.owner} />
            {doc.error && <KeyValueRow label={__('Error')} value={messageToPlainText(doc.error)} />}
            <DrawerSectionLabel>{__('Items')}</DrawerSectionLabel>
            <DataTable columns={itemColumns} rows={doc.items} />
            {(doc.correction_stock_entries?.length ?? 0) > 0 && (
              <>
                <DrawerSectionLabel>{__('Stock entries')}</DrawerSectionLabel>
                {doc.correction_stock_entries?.map((entry) => (
                  <KeyValueRow
                    key={entry.stock_entry}
                    label={
                      doc.items.find((item) => item.item_code === entry.item_code)?.item_name || entry.item_code
                    }
                    value={<DeskLink doctype="Stock Entry" name={entry.stock_entry} label={entry.stock_entry} />}
                  />
                ))}
              </>
            )}
            <div className="pt-3">
              <DeskLink doctype={CORRECTION_DOCTYPE} name={doc.name} label={__('Open in Desk')} />
            </div>
          </>
        )}
      </Drawer>

      {form && (
        <DepartmentEntryDrawer
          kind="correction"
          departments={departments}
          initialDepartment={department}
          draft={form.draft}
          canSubmit={Boolean(allowed?.submit)}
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

export default StockCorrectionPage;
