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
  Input,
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
import { useBranchContext } from '../../context/BranchContext';
import { DeskLink } from '../../components/DeskLink';
import {
  departmentStockService,
  DepartmentOption,
  IssueAuthorizationRow,
  PlanComponentDemand,
  StockMovementRow,
  WastageRow,
  WASTAGE_REASON_CATEGORIES,
  WastageReasonCategory,
} from '../../services/departmentStock';
import { __ } from '../../i18n';

/** Roles permitted to view department stock/issue read screens. Mirrors the
 * role strings used in the V3-31/V3-32/V3-33 backend permission checks and
 * doctype permission rows (`System Manager`, `Production Manager`). `Stock
 * Manager` is included per this task's ask; see the final report for a note
 * that the backend does not currently grant it any permission on these
 * doctypes. */
export const DEPARTMENT_STOCK_ALLOWED_ROLES = ['Production Manager', 'Stock Manager', 'System Manager', 'URY Manager'];

/** Roles permitted to request a new issue authorization and log usable output. */
const ISSUE_ROLES = ['Production Manager', 'System Manager'];

/** Roles permitted to capture a wastage record. Mirrors
 * `ury.ury.api.ury_wastage.CAPTURE_ROLES`. */
const CAPTURE_ROLES = ['Production Manager', 'System Manager', 'URY Manager'];

/** Roles permitted to approve/reject a captured wastage record. Mirrors
 * `ury.ury.api.ury_wastage.APPROVE_ROLES`. */
const APPROVE_ROLES = ['Stock Manager', 'System Manager', 'URY Manager'];

const getDefaultFromDate = () => {
  const d = new Date();
  d.setDate(d.getDate() - 7);
  return d.toISOString().slice(0, 10);
};

const getToday = () => new Date().toISOString().slice(0, 10);

/** Frappe/frappe-js-sdk error objects carry the real message inside
 * `_server_messages` (a JSON-encoded array of JSON-encoded {message} objects)
 * or `.exception`, not in `.message` (which is often just "417"/"400").
 * Mirrors the identical helper in `AiAssistantSettingsPage.tsx` and
 * `CommissionSettingsPage.tsx`. */
function getErrorMessage(err: any, fallback: string): string {
  try {
    const serverMessages = err?._server_messages ? JSON.parse(err._server_messages) : null;
    if (serverMessages?.length) {
      const first = JSON.parse(serverMessages[0]);
      if (first?.message) return first.message;
    }
  } catch {
    // fall through to other shapes below
  }
  if (typeof err?.exception === 'string') {
    const lastLine = err.exception.trim().split('\n').pop();
    if (lastLine) return lastLine.replace(/^\w+(\.\w+)*Error:\s*/, '');
  }
  return err?.message || fallback;
}

const formatQty = (value: number) => (Number.isInteger(value) ? String(value) : value.toFixed(2));


/** Mirrors `StoreIssuePage.tsx`'s badge mapping for `URY Issue
 * Authorization.status`. */
const authorizationBadgeVariant = (status: string): 'success' | 'warning' | 'pending' | 'cancelled' => {
  const normalized = status.toLowerCase();
  if (normalized === 'authorized') return 'success';
  if (normalized === 'cancelled' || normalized === 'rejected') return 'cancelled';
  if (normalized === 'draft' || normalized === 'pending') return 'pending';
  return 'warning';
};

/** Mirrors `WastagePage.tsx`'s badge mapping for `URY Issue
 * Wastage.status`. */
const wastageBadgeVariant = (status: string): 'success' | 'danger' | 'pending' | 'secondary' => {
  if (status === 'Authorized' || status === 'Submitted') return 'success';
  if (status === 'Rejected') return 'danger';
  if (status === 'Draft' || status === 'Approved') return 'pending';
  return 'secondary';
};

/** `URY Stock Movement.movement_type` badge -- Transfer/Receipt/Return are
 * peers, not a status progression, so this uses neutral/informational
 * variants rather than success/danger semantics. */
const movementBadgeVariant = (movementType: StockMovementRow['movement_type']): 'info' | 'success' | 'secondary' => {
  if (movementType === 'Receipt') return 'success';
  if (movementType === 'Return') return 'secondary';
  return 'info';
};

/** A row is "fully issued" once nothing remains against its authorized
 * quantity. `remaining_after_qty` is the backend's own running entitlement
 * balance, so this reuses it rather than re-deriving issue state. Mirrors
 * `StoreIssuePage.tsx`. */
const isFullyIssued = (row: IssueAuthorizationRow) => row.remaining_after_qty <= 0;

interface DepartmentStockRoleGateProps {
  children: React.ReactNode;
}

/** Isolated role gate for this screen. Distinct from the app-wide
 * `RoleGuard` (which only recognizes the `URY Manager` role), since this
 * read-only screen has its own, narrower allowed-role set. */
export const DepartmentStockRoleGate: React.FC<DepartmentStockRoleGateProps> = ({ children }) => {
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
        const allowed = (roles || []).some((role) => DEPARTMENT_STOCK_ALLOWED_ROLES.includes(role));
        if (!cancelled) setStatus(allowed ? 'allowed' : 'denied');
      } catch (e) {
        console.error('Failed to check department stock access role', e);
        if (!cancelled) setStatus('denied');
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  if (status === 'loading') {
    return (
      <div className="flex items-center justify-center py-16" data-testid="department-stock-role-loading">
        <Spinner className="h-8 w-8 text-primary" />
      </div>
    );
  }

  if (status === 'denied') {
    return (
      <Card className="w-full max-w-md p-6 text-center" data-testid="department-stock-access-denied">
        <h2 className="mb-2 text-lg font-semibold text-foreground">{__('Access Denied')}</h2>
        <p className="text-muted-foreground">
          {__('You need the Production Manager, Stock Manager, URY Manager, or System Manager role to view this section.')}
        </p>
      </Card>
    );
  }

  return <>{children}</>;
};

interface CaptureWastageFormProps {
  authorization: IssueAuthorizationRow;
  onCancel: () => void;
  onSuccess: () => void;
  onError: (message: string) => void;
}

const CaptureWastageForm: React.FC<CaptureWastageFormProps> = ({ authorization, onCancel, onSuccess, onError }) => {
  const [wastedQty, setWastedQty] = useState('');
  const [reasonCategory, setReasonCategory] = useState<WastageReasonCategory>(WASTAGE_REASON_CATEGORIES[0]);
  const [reasonNotes, setReasonNotes] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    const qty = Number(wastedQty);
    if (!qty || qty <= 0) return;
    setSubmitting(true);
    try {
      await departmentStockService.captureWastage({
        issue_authorization: authorization.name,
        wasted_qty: qty,
        reason_category: reasonCategory,
        reason_notes: reasonNotes || undefined,
        branch: authorization.branch,
        company: authorization.company,
      });
      onSuccess();
    } catch (err) {
      onError(getErrorMessage(err, __('Unable to capture wastage for this issue authorization.')));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <form onSubmit={handleSubmit} className="mt-2 flex flex-col gap-2 rounded-md border border-border bg-muted p-3">
      <label className="flex flex-col text-xs font-medium text-muted-foreground">
        {__('Wasted Qty')}
        <Input
          aria-label={__('Wasted quantity')}
          type="number"
          min="0"
          step="any"
          value={wastedQty}
          onChange={(event) => setWastedQty(event.target.value)}
          className="mt-1"
          required
        />
      </label>
      <label className="flex flex-col text-xs font-medium text-muted-foreground">
        {__('Reason')}
        <Select
          aria-label={__('Reason category')}
          value={reasonCategory}
          onChange={(event) => setReasonCategory(event.target.value as WastageReasonCategory)}
          className="mt-1"
        >
          {WASTAGE_REASON_CATEGORIES.map((category) => (
            <option key={category} value={category}>
              {category}
            </option>
          ))}
        </Select>
      </label>
      <label className="flex flex-col text-xs font-medium text-muted-foreground">
        {__('Notes (optional)')}
        <Input
          aria-label={__('Reason notes')}
          type="text"
          value={reasonNotes}
          onChange={(event) => setReasonNotes(event.target.value)}
          className="mt-1"
        />
      </label>
      <div className="flex gap-2">
        <Button type="submit" disabled={submitting}>
          {__('Submit Wastage')}
        </Button>
        <Button type="button" variant="outline" onClick={onCancel}>
          {__('Cancel')}
        </Button>
      </div>
    </form>
  );
};

const CHECK_TYPE_OPTIONS = ['Routine', 'Scheduled', 'Spot-Check', 'Manual'];

interface LogYieldCheckFormProps {
  authorization: IssueAuthorizationRow;
  onCancel: () => void;
  onSuccess: () => void;
  onError: (message: string) => void;
}

const LogYieldCheckForm: React.FC<LogYieldCheckFormProps> = ({ authorization, onCancel, onSuccess, onError }) => {
  const [outputQty, setOutputQty] = useState('');
  const [checkType, setCheckType] = useState<string>(CHECK_TYPE_OPTIONS[0]);
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    const qty = Number(outputQty);
    if (!qty || qty < 0) return;
    setSubmitting(true);
    try {
      await departmentStockService.recordYieldCheck({
        item: authorization.component_item,
        branch: authorization.branch || '',
        company: authorization.company || '',
        input_qty: authorization.authorized_qty,
        output_qty: qty,
        stock_uom: authorization.stock_uom || '',
        check_type: checkType,
        issue_authorization: authorization.name,
        department: authorization.department,
        production_unit: authorization.production_unit,
      });
      onSuccess();
    } catch (err) {
      onError(getErrorMessage(err, __('Unable to log usable output for this issue authorization.')));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <form onSubmit={handleSubmit} className="mt-2 flex flex-col gap-2 rounded-md border border-border bg-muted p-3">
      <p className="mb-1 text-xs text-muted-foreground">
        <span className="font-medium">{__('Note:')}</span> {__('This records a measurement for reporting only. It does not create or move stock.')}
      </p>
      <label className="flex flex-col text-xs font-medium text-muted-foreground">
        {__('Input Qty (authorized amount)')}
        <span className="mt-1 rounded-md border border-border bg-card px-2 py-1.5 text-sm text-foreground">
          {formatQty(authorization.authorized_qty)} {authorization.stock_uom || ''}
        </span>
        <span className="mt-1 text-xs font-normal text-text-tertiary">
          {__('This is the authorized quantity and is not editable here. If the actual quantity physically issued differs, record it on the URY Yield Check document in the Desk.')}
        </span>
      </label>
      <label className="flex flex-col text-xs font-medium text-muted-foreground">
        {__('Output Qty')}
        <Input
          aria-label={__('Output quantity')}
          type="number"
          min="0"
          step="any"
          value={outputQty}
          onChange={(event) => setOutputQty(event.target.value)}
          className="mt-1"
          required
        />
      </label>
      <label className="flex flex-col text-xs font-medium text-muted-foreground">
        {__('Check Type')}
        <Select
          aria-label={__('Check type')}
          value={checkType}
          onChange={(event) => setCheckType(event.target.value)}
          className="mt-1"
        >
          {CHECK_TYPE_OPTIONS.map((type) => (
            <option key={type} value={type}>
              {type}
            </option>
          ))}
        </Select>
      </label>
      <div className="flex gap-2">
        <Button type="submit" disabled={submitting}>
          {__('Log Output')}
        </Button>
        <Button type="button" variant="outline" onClick={onCancel}>
          {__('Cancel')}
        </Button>
      </div>
    </form>
  );
};

interface RequestAuthorizationFormProps {
  branch: string;
  department: string;
  departmentName: string;
  onCancel: () => void;
  onSuccess: () => void;
  onError: (message: string) => void;
}

/** Cascading Request Authorization form: Plan is auto-resolved for the
 * active branch/date (an amateur operator should never need to know or type
 * an internal Sales Plan document name), Department is inherited from the
 * page's already-selected department, and Component is a dropdown of what
 * that department's approved plan actually requires -- not a raw item code
 * field. Quantity is pre-filled from the plan's required quantity for the
 * chosen component but stays editable. See the final report for the
 * upstream data gap that leaves the Component dropdown empty until the
 * Sales Plan's frozen demand vector is actually populated. */
const RequestAuthorizationForm: React.FC<RequestAuthorizationFormProps> = ({
  branch,
  department,
  departmentName,
  onCancel,
  onSuccess,
  onError,
}) => {
  const [loadingPlan, setLoadingPlan] = useState(true);
  const [planName, setPlanName] = useState<string | null>(null);
  const [planStatus, setPlanStatus] = useState<string | null>(null);
  const [componentOptions, setComponentOptions] = useState<PlanComponentDemand[]>([]);
  const [componentItem, setComponentItem] = useState('');
  const [requestedQty, setRequestedQty] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [planError, setPlanError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoadingPlan(true);
    setPlanError(null);
    setComponentOptions([]);
    setComponentItem('');
    setRequestedQty('');

    (async () => {
      try {
        const plan = await departmentStockService.getActivePlan(branch, getToday());
        if (cancelled) return;
        if (!plan) {
          setPlanName(null);
          setPlanStatus(null);
          setPlanError(__('No approved sales plan was found for this branch today.'));
          return;
        }
        setPlanName(plan.name);
        setPlanStatus(plan.status);
        const forDepartment = plan.demandVector.filter((row) => row.department === department);
        setComponentOptions(forDepartment);
        if (forDepartment.length === 0) {
          setPlanError(
            __('This plan has no required components recorded yet for this department, so there is nothing to request against.')
          );
        }
      } catch {
        if (!cancelled) {
          setPlanName(null);
          setPlanStatus(null);
          setPlanError(__('Unable to load the active sales plan for this branch.'));
        }
      } finally {
        if (!cancelled) setLoadingPlan(false);
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [branch, department]);

  const selectedComponent = componentOptions.find((row) => row.component_item === componentItem);

  const handleComponentChange = (value: string) => {
    setComponentItem(value);
    const row = componentOptions.find((option) => option.component_item === value);
    setRequestedQty(row ? String(row.required_qty) : '');
  };

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    const qty = Number(requestedQty);
    if (!planName || !department || !componentItem || !qty || qty <= 0) return;
    setSubmitting(true);
    try {
      await departmentStockService.createIssueAuthorization({
        plan: planName,
        department,
        component_item: componentItem,
        requested_qty: qty,
        branch: branch === 'all' ? undefined : branch,
      });
      onSuccess();
    } catch (err) {
      onError(getErrorMessage(err, __('Unable to create issue authorization for this plan and component.')));
    } finally {
      setSubmitting(false);
    }
  };

  if (loadingPlan) {
    return (
      <div className="mt-3 flex items-center justify-center rounded-md border border-border bg-muted p-6">
        <Spinner className="h-6 w-6 text-primary" />
      </div>
    );
  }

  return (
    <form
      onSubmit={handleSubmit}
      className="mt-3 flex flex-col gap-2 rounded-md border border-border bg-muted p-3 sm:flex-row sm:items-end sm:flex-wrap"
    >
      <div className="flex flex-col text-xs font-medium text-muted-foreground">
        {__('Plan')}
        <span className="mt-1 rounded-md border border-border bg-card px-2 py-1.5 text-sm text-foreground">
          {planName || __('No active plan')}
          {planStatus ? ` (${planStatus})` : ''}
        </span>
      </div>
      <div className="flex flex-col text-xs font-medium text-muted-foreground">
        {__('Department')}
        <span className="mt-1 rounded-md border border-border bg-card px-2 py-1.5 text-sm text-foreground">
          {departmentName}
        </span>
      </div>
      <label className="flex flex-col text-xs font-medium text-muted-foreground">
        {__('Required Component')}
        <Select
          aria-label={__('Required component')}
          value={componentItem}
          onChange={(event) => handleComponentChange(event.target.value)}
          className="mt-1"
          disabled={componentOptions.length === 0}
          required
        >
          <option value="">{__('Select component')}</option>
          {componentOptions.map((option) => (
            <option key={option.component_item} value={option.component_item}>
              {option.component_item_name || option.component_item}
            </option>
          ))}
        </Select>
      </label>
      <label className="flex flex-col text-xs font-medium text-muted-foreground">
        {__('Requested Qty')}
        <Input
          aria-label={__('Requested quantity')}
          type="number"
          min="0"
          step="any"
          value={requestedQty}
          onChange={(event) => setRequestedQty(event.target.value)}
          className="mt-1"
          disabled={!componentItem}
          required
        />
        {selectedComponent && (
          <span className="mt-1 text-xs font-normal text-text-tertiary">
            {__('Suggested:')} {formatQty(selectedComponent.required_qty)} {selectedComponent.stock_uom || ''}
          </span>
        )}
      </label>
      <div className="flex gap-2">
        <Button type="submit" disabled={submitting || !planName || !componentItem}>
          {__('Request Authorization')}
        </Button>
        <Button type="button" variant="outline" onClick={onCancel}>
          {__('Cancel')}
        </Button>
      </div>
      {planError && <p className="w-full text-xs font-normal text-destructive">{planError}</p>}
    </form>
  );
};

const DepartmentStockContent: React.FC = () => {
  const { activeBranchId } = useBranchContext();
  const [department, setDepartment] = useState('');
  const [fromDate, setFromDate] = useState(getDefaultFromDate);
  const [toDate, setToDate] = useState(getToday);
  const [authorizations, setAuthorizations] = useState<IssueAuthorizationRow[]>([]);
  const [movements, setMovements] = useState<StockMovementRow[]>([]);
  const [wastageRows, setWastageRows] = useState<WastageRow[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [refreshToken, setRefreshToken] = useState(0);

  const [departmentOptions, setDepartmentOptions] = useState<DepartmentOption[]>([]);
  const [userRoles, setUserRoles] = useState<string[]>([]);
  const [showRequestForm, setShowRequestForm] = useState(false);

  const [selectedAuthorization, setSelectedAuthorization] = useState<IssueAuthorizationRow | null>(null);
  const [showCaptureForm, setShowCaptureForm] = useState(false);
  const [showLogYieldForm, setShowLogYieldForm] = useState(false);
  const [selectedWastage, setSelectedWastage] = useState<WastageRow | null>(null);
  const [wastageDrawerAction, setWastageDrawerAction] = useState<'approve' | 'reject' | 'submit' | null>(null);
  const [wastageDrawerBusy, setWastageDrawerBusy] = useState(false);
  const [selectedMovement, setSelectedMovement] = useState<StockMovementRow | null>(null);

  const canCapture = userRoles.some((role) => CAPTURE_ROLES.includes(role));
  const canIssue = userRoles.some((role) => ISSUE_ROLES.includes(role));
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
        console.error('Failed to load department stock user roles', e);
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
        if (cancelled) return;
        setDepartmentOptions(rows);
        // Default to the first department so the page loads with real data
        // instead of an empty state; only when nothing is selected yet, or
        // the previously selected department isn't valid for this branch.
        setDepartment((current) => {
          if (current && rows.some((row) => row.name === current)) return current;
          return rows[0]?.name || '';
        });
      })
      .catch(() => {
        if (!cancelled) setDepartmentOptions([]);
      });
    return () => {
      cancelled = true;
    };
  }, [activeBranchId]);

  useEffect(() => {
    if (!department) {
      setAuthorizations([]);
      setMovements([]);
      setWastageRows([]);
      return;
    }

    let cancelled = false;
    setLoading(true);
    setError(null);

    (async () => {
      try {
        const filters = {
          branch: activeBranchId,
          department,
          from_date: fromDate,
          to_date: toDate,
        };
        const [authRows, movementRows, wastage] = await Promise.all([
          departmentStockService.listIssueAuthorizations(filters),
          departmentStockService.listStockMovements(filters),
          departmentStockService.listWastage(filters),
        ]);
        if (cancelled) return;
        setAuthorizations(authRows);
        setMovements(movementRows);
        setWastageRows(wastage);
      } catch {
        if (!cancelled) {
          setAuthorizations([]);
          setMovements([]);
          setWastageRows([]);
          setError(__('Unable to load department stock and issue authorization data.'));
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
    setActionError(null);
    setShowRequestForm(false);
    setShowCaptureForm(false);
    setShowLogYieldForm(false);
    setSelectedAuthorization(null);
    setWastageDrawerAction(null);
    setWastageDrawerBusy(false);
    setSelectedWastage(null);
    setRefreshToken((token) => token + 1);
  };

  const closeWastageDrawer = () => {
    setSelectedWastage(null);
    setWastageDrawerAction(null);
    setWastageDrawerBusy(false);
  };

  const handleWastageDrawerConfirm = async () => {
    if (!selectedWastage || !wastageDrawerAction) return;
    setActionError(null);
    setWastageDrawerBusy(true);
    try {
      const act = {
        approve: departmentStockService.approveWastage,
        reject: departmentStockService.rejectWastage,
        submit: departmentStockService.submitWastage,
      }[wastageDrawerAction];
      await act(selectedWastage.name);
      refresh();
    } catch {
      setActionError(
        {
          approve: __('Unable to approve this wastage record.'),
          reject: __('Unable to reject this wastage record.'),
          submit: __('Unable to submit this wastage record.'),
        }[wastageDrawerAction]
      );
      setWastageDrawerBusy(false);
    }
  };

  const departmentName = (dept: string) =>
    departmentOptions.find((opt) => opt.name === dept)?.department_name || dept;

  /**
   * KPI figures computed strictly from the three real datasets already
   * fetched for this department/date range -- no fabricated opening-value,
   * yield %, or "Supports" figures (those fields don't exist on
   * `IssueAuthorizationRow`, `WastageRow`, or `StockMovementRow`; see
   * `departmentStock.ts`). "Wastage Value" reuses `WastageRow.valuation_amount`,
   * the same real field `WastagePage.tsx`'s KPI strip uses.
   */
  const kpis = useMemo<KpiItemProps[]>(() => {
    const fullyIssuedCount = authorizations.filter(isFullyIssued).length;
    const totalWastageValue = wastageRows.reduce((sum, row) => sum + (row.valuation_amount ?? 0), 0);

    const items: KpiItemProps[] = [
      { label: __('Issue Lines'), value: authorizations.length },
      { label: __('Fully Issued'), value: fullyIssuedCount, tone: 'default' },
      { label: __('Wastage Entries'), value: wastageRows.length, tone: wastageRows.length > 0 ? 'danger' : 'default' },
      { label: __('Wastage Value'), value: formatCurrency(totalWastageValue), tone: 'danger' },
      { label: __('Stock Movements'), value: movements.length },
    ];
    return items;
  }, [authorizations, wastageRows, movements]);

  const authorizationColumns: DataTableColumn<IssueAuthorizationRow>[] = [
    {
      key: 'plan',
      header: __('Plan'),
      render: (row) => <span className="font-medium text-foreground">{row.plan}</span>,
    },
    {
      key: 'component_item',
      header: __('Component'),
      render: (row) => row.component_item_name || row.component_item,
    },
    {
      key: 'authorized_qty',
      header: __('Authorized Qty'),
      align: 'right',
      render: (row) => (
        <span className={numericCellClass}>
          {formatQty(row.authorized_qty)} {row.stock_uom}
        </span>
      ),
    },
    {
      key: 'remaining_after_qty',
      header: __('Remaining Entitlement'),
      align: 'right',
      render: (row) => (
        <span className={numericCellClass}>
          {formatQty(row.remaining_after_qty)} {row.stock_uom}
        </span>
      ),
    },
    {
      key: 'status',
      header: __('Status'),
      render: (row) => <Badge variant={authorizationBadgeVariant(row.status)}>{row.status}</Badge>,
    },
  ];

  const wastageColumns: DataTableColumn<WastageRow>[] = [
    {
      key: 'component_item',
      header: __('Component'),
      render: (row) => <span className="font-medium text-foreground">{row.component_item}</span>,
    },
    {
      key: 'wasted_qty',
      header: __('Wasted Qty'),
      align: 'right',
      render: (row) => <span className={numericCellClass}>{formatQty(row.wasted_qty)}</span>,
    },
    {
      key: 'status',
      header: __('Status'),
      render: (row) => <Badge variant={wastageBadgeVariant(row.status)}>{row.status}</Badge>,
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

  const movementColumns: DataTableColumn<StockMovementRow>[] = [
    {
      key: 'movement_type',
      header: __('Type'),
      render: (row) => <Badge variant={movementBadgeVariant(row.movement_type)}>{row.movement_type}</Badge>,
    },
    {
      key: 'component_item',
      header: __('Component'),
      render: (row) => <span className="font-medium text-foreground">{row.component_item}</span>,
    },
    {
      key: 'qty',
      header: __('Qty'),
      align: 'right',
      render: (row) => (
        <span className={numericCellClass}>
          {formatQty(row.qty)} {row.stock_uom}
        </span>
      ),
    },
    {
      key: 'from_location',
      header: __('From'),
      render: (row) => row.from_location || '-',
    },
    {
      key: 'to_location',
      header: __('To'),
      render: (row) => row.to_location || '-',
    },
    {
      key: 'posting_datetime',
      header: __('Posted'),
      render: (row) => row.posting_datetime || '-',
    },
  ];

  return (
    <Page>
      <div className="-mx-page-x -mt-page-top border-b border-border px-page-x pb-4 pt-page-top">
        <h1 className="text-xl font-semibold text-foreground">{__('Department Stock & Issue Authorizations')}</h1>
        <p className="mt-1 text-sm text-text-tertiary">
          {__('Read-only view of authorized issue quantities, remaining entitlement, and related stock movements for a department.')}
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
              <option value="">{__('Select department')}</option>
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

      {!department ? (
        <Section>
          <Card className="p-10 text-center text-sm text-text-tertiary">{__('Select a department to view its data.')}</Card>
        </Section>
      ) : error ? (
        <Section>
          <Card className="border-destructive-tint-border bg-destructive-tint p-6 text-sm text-destructive">{error}</Card>
        </Section>
      ) : (
        <Section>
          <KpiStrip items={kpis} />

          {actionError && (
            <Card className="border-destructive-tint-border bg-destructive-tint p-4 text-sm text-destructive">{actionError}</Card>
          )}

          <section>
            <div className="mb-2 flex items-center justify-between">
              <h2 className="text-sm font-semibold tracking-wide text-muted-foreground">{__('Issue Authorizations')}</h2>
              {canIssue && !showRequestForm && (
                <Button type="button" variant="outline" onClick={() => setShowRequestForm(true)}>
                  {__('Request Authorization')}
                </Button>
              )}
            </div>

            {showRequestForm && (
              <RequestAuthorizationForm
                branch={activeBranchId}
                department={department}
                departmentName={
                  departmentOptions.find((opt) => opt.name === department)?.department_name || department
                }
                onCancel={() => setShowRequestForm(false)}
                onSuccess={refresh}
                onError={setActionError}
              />
            )}

            <div className="mt-2">
              <DataTable
                columns={authorizationColumns}
                rows={authorizations}
                isLoading={loading}
                emptyMessage={__('No issue authorizations found for this department and date range.')}
                onRowClick={(row) => {
                  setSelectedAuthorization(row);
                  setShowCaptureForm(false);
                }}
              />
            </div>
          </section>

          <section>
            <h2 className="mb-2 text-sm font-semibold tracking-wide text-muted-foreground">{__('Wastage')}</h2>
            <DataTable
              columns={wastageColumns}
              rows={wastageRows}
              isLoading={loading}
              emptyMessage={__('No wastage records found for this department and date range.')}
              onRowClick={(row) => {
                setSelectedWastage(row);
                setWastageDrawerAction(null);
              }}
            />
          </section>

          <section>
            <h2 className="mb-2 text-sm font-semibold tracking-wide text-muted-foreground">{__('Related Stock Movements')}</h2>
            <DataTable
              columns={movementColumns}
              rows={movements}
              isLoading={loading}
              emptyMessage={__('No transfers, receipts, or returns found for this department and date range.')}
              onRowClick={setSelectedMovement}
            />
          </section>
        </Section>
      )}

      <Drawer
        open={selectedAuthorization !== null}
        onClose={() => {
          setSelectedAuthorization(null);
          setShowCaptureForm(false);
          setShowLogYieldForm(false);
        }}
        title={selectedAuthorization ? selectedAuthorization.component_item_name || selectedAuthorization.component_item : __('Issue authorization')}
        footer={
          selectedAuthorization && canCapture && selectedAuthorization.status === 'Authorized' && !showCaptureForm && !showLogYieldForm ? (
            <div className="flex gap-2">
              {/* A Yield Check and an Issue Wastage record are mutually exclusive
               * per authorization (both would double-count the same shortfall).
               * Hide each action once the other kind of record already exists,
               * as a first line of defense in front of the server-side guards
               * in `ury_yield_check.py::validate_no_duplicate_wastage` and its
               * mirror in `ury.ury.api.ury_wastage.capture_wastage`. */}
              {!selectedAuthorization.has_yield_check && (
                <Button type="button" onClick={() => setShowCaptureForm(true)}>
                  {__('Capture Wastage')}
                </Button>
              )}
              {canIssue && !selectedAuthorization.has_wastage && (
                <Button type="button" variant="outline" onClick={() => setShowLogYieldForm(true)}>
                  {__('Log Usable Output')}
                </Button>
              )}
            </div>
          ) : undefined
        }
      >
        {selectedAuthorization && (
          <>
            <DrawerSectionLabel>{__('Details')}</DrawerSectionLabel>
            <KeyValueRow label={__('Plan')} value={selectedAuthorization.plan} />
            <KeyValueRow label={__('Department')} value={departmentName(selectedAuthorization.department)} />
            <KeyValueRow
              label={__('Component')}
              value={selectedAuthorization.component_item_name || selectedAuthorization.component_item}
            />
            <KeyValueRow
              label={__('Status')}
              value={<Badge variant={authorizationBadgeVariant(selectedAuthorization.status)}>{selectedAuthorization.status}</Badge>}
            />
            <KeyValueRow
              label={__('Required qty')}
              value={`${formatQty(selectedAuthorization.required_qty)} ${selectedAuthorization.stock_uom || ''}`}
            />
            <KeyValueRow
              label={__('Authorized qty')}
              value={`${formatQty(selectedAuthorization.authorized_qty)} ${selectedAuthorization.stock_uom || ''}`}
            />
            <KeyValueRow
              label={__('Remaining entitlement')}
              value={`${formatQty(selectedAuthorization.remaining_after_qty)} ${selectedAuthorization.stock_uom || ''}`}
            />
            {selectedAuthorization.production_unit && (
              <KeyValueRow label={__('Production unit')} value={selectedAuthorization.production_unit} />
            )}
            {selectedAuthorization.branch && <KeyValueRow label={__('Branch')} value={selectedAuthorization.branch} />}
            {selectedAuthorization.company && <KeyValueRow label={__('Company')} value={selectedAuthorization.company} />}
            {selectedAuthorization.creation && <KeyValueRow label={__('Created')} value={selectedAuthorization.creation} />}

            {showCaptureForm && (
              <>
                <DrawerSectionLabel>{__('Capture Wastage')}</DrawerSectionLabel>
                <CaptureWastageForm
                  authorization={selectedAuthorization}
                  onCancel={() => setShowCaptureForm(false)}
                  onSuccess={refresh}
                  onError={setActionError}
                />
              </>
            )}

            {showLogYieldForm && (
              <>
                <DrawerSectionLabel>{__('Log Usable Output')}</DrawerSectionLabel>
                <LogYieldCheckForm
                  authorization={selectedAuthorization}
                  onCancel={() => setShowLogYieldForm(false)}
                  onSuccess={refresh}
                  onError={setActionError}
                />
              </>
            )}
          </>
        )}
      </Drawer>

      <Drawer
        open={selectedWastage !== null}
        onClose={closeWastageDrawer}
        title={selectedWastage ? selectedWastage.component_item : __('Wastage entry')}
        footer={
          selectedWastage && canApprove && ['Draft', 'Approved'].includes(selectedWastage.status) ? (
            wastageDrawerAction ? (
              <>
                <span className="me-auto self-center text-xs text-muted-foreground">
                  {{ approve: __('Approve this entry?'), reject: __('Reject this entry?'), submit: __('Submit and write off the stock?') }[wastageDrawerAction]}
                </span>
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => setWastageDrawerAction(null)}
                  disabled={wastageDrawerBusy}
                >
                  {__('Cancel')}
                </Button>
                <Button type="button" onClick={handleWastageDrawerConfirm} disabled={wastageDrawerBusy}>
                  {__('Confirm')}
                </Button>
              </>
            ) : selectedWastage.status === 'Approved' ? (
              <Button type="button" onClick={() => setWastageDrawerAction('submit')}>
                {__('Submit')}
              </Button>
            ) : (
              <>
                <Button type="button" variant="outline" onClick={() => setWastageDrawerAction('reject')}>
                  {__('Reject')}
                </Button>
                <Button type="button" onClick={() => setWastageDrawerAction('approve')}>
                  {__('Approve')}
                </Button>
              </>
            )
          ) : undefined
        }
      >
        {selectedWastage && (
          <>
            <DrawerSectionLabel>{__('Details')}</DrawerSectionLabel>
            <KeyValueRow label={__('Component')} value={selectedWastage.component_item} />
            <KeyValueRow label={__('Department')} value={departmentName(selectedWastage.department)} />
            <KeyValueRow label={__('Wasted qty')} value={formatQty(selectedWastage.wasted_qty)} />
            <KeyValueRow
              label={__('Status')}
              value={<Badge variant={wastageBadgeVariant(selectedWastage.status)}>{selectedWastage.status}</Badge>}
            />
            {selectedWastage.branch !== undefined && <KeyValueRow label={__('Branch')} value={selectedWastage.branch} />}
            {selectedWastage.company !== undefined && <KeyValueRow label={__('Company')} value={selectedWastage.company} />}
            {selectedWastage.valuation_rate !== undefined && (
              <KeyValueRow label={__('Valuation rate')} value={formatCurrency(selectedWastage.valuation_rate)} />
            )}
            {selectedWastage.valuation_amount !== undefined && (
              <KeyValueRow label={__('Valuation amount')} value={formatCurrency(selectedWastage.valuation_amount)} />
            )}
          </>
        )}
      </Drawer>

      <Drawer
        open={selectedMovement !== null}
        onClose={() => setSelectedMovement(null)}
        title={selectedMovement ? selectedMovement.component_item : __('Stock movement')}
      >
        {selectedMovement && (
          <>
            <DrawerSectionLabel>{__('Details')}</DrawerSectionLabel>
            <KeyValueRow
              label={__('Type')}
              value={<Badge variant={movementBadgeVariant(selectedMovement.movement_type)}>{selectedMovement.movement_type}</Badge>}
            />
            <KeyValueRow label={__('Component')} value={selectedMovement.component_item} />
            <KeyValueRow label={__('Department')} value={departmentName(selectedMovement.department)} />
            <KeyValueRow
              label={__('Qty')}
              value={`${formatQty(selectedMovement.qty)} ${selectedMovement.stock_uom || ''}`}
            />
            <KeyValueRow label={__('From')} value={selectedMovement.from_location || '-'} />
            <KeyValueRow label={__('To')} value={selectedMovement.to_location || '-'} />
            <KeyValueRow label={__('Posted')} value={selectedMovement.posting_datetime || '-'} />
            <KeyValueRow label={__('Issue authorization')} value={selectedMovement.issue_authorization} />
            {selectedMovement.branch && <KeyValueRow label={__('Branch')} value={selectedMovement.branch} />}
            {selectedMovement.company && <KeyValueRow label={__('Company')} value={selectedMovement.company} />}

            {/* Link to the editable URY Stock Movement document in the desk. This screen is read-only. */}
            <div className="pt-3">
              <DeskLink doctype="URY Stock Movement" name={selectedMovement.name} label={__('Open in Desk')} />
            </div>
          </>
        )}
      </Drawer>
    </Page>
  );
};

export const DepartmentStockPage: React.FC = () => (
  <DepartmentStockRoleGate>
    <DepartmentStockContent />
  </DepartmentStockRoleGate>
);

export default DepartmentStockPage;
