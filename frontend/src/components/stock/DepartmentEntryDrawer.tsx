import React, { useEffect, useMemo, useState } from 'react';
import { Button, Card, Checkbox, DatePicker, Drawer, Input, Select, Textarea, showToast } from '@ury/ui';
import { formatCurrency, parseFrappeError } from '@ury/core';
import {
  DepartmentItem,
  EntryDepartment,
  EntryItem,
  departmentStockEntryService,
} from '../../services/departmentStockEntry';
import { WASTAGE_REASON_CATEGORIES } from '../../services/departmentStock';
import { EntryItemsTable } from './EntryItemsTable';
import { EntryKind, EntryValues, collectEntries, isValidQuantity, rowValue } from './entryQuantities';
import { localToday } from './entryDates';
import { __ } from '../../i18n';

/** An existing draft being edited. */
export interface EntryDraft {
  name: string;
  department: string;
  items: EntryItem[];
  /** Set in Desk: Raw or Processed. Items of the other type are refused on save. */
  correctionType?: string;
  reasonCategory?: string;
  reasonNotes?: string;
  /** Set when the draft was saved with its own posting date. */
  postingDate?: string;
  postingTime?: string;
}

interface DepartmentEntryDrawerProps {
  kind: EntryKind;
  departments: EntryDepartment[];
  initialDepartment: string;
  draft?: EntryDraft;
  /** Off for wastage, which is approved and submitted from the list. */
  canSubmit?: boolean;
  onClose: () => void;
  onSaved: () => void;
}

const fieldLabel = 'flex flex-col gap-1 text-xs font-medium text-muted-foreground';

const draftValues = (draft?: EntryDraft): EntryValues =>
  Object.fromEntries((draft?.items ?? []).map((item) => [item.item_code, String(item.qty)]));

export const DepartmentEntryDrawer: React.FC<DepartmentEntryDrawerProps> = ({
  kind,
  departments,
  initialDepartment,
  draft,
  canSubmit = false,
  onClose,
  onSaved,
}) => {
  const isCorrection = kind === 'correction';
  const [department, setDepartment] = useState(
    draft?.department || initialDepartment || (departments.length === 1 ? departments[0].name : '')
  );
  const [items, setItems] = useState<DepartmentItem[]>([]);
  const [itemsLoaded, setItemsLoaded] = useState(false);
  const [values, setValues] = useState<EntryValues>(() => draftValues(draft));
  const [reasonCategory, setReasonCategory] = useState(draft?.reasonCategory ?? '');
  const [reasonNotes, setReasonNotes] = useState(draft?.reasonNotes ?? '');
  const [editPosting, setEditPosting] = useState(Boolean(draft?.postingDate));
  const [postingDate, setPostingDate] = useState(draft?.postingDate ?? localToday());
  const [postingTime, setPostingTime] = useState(draft?.postingTime ?? '00:00');
  const [isConfirming, setIsConfirming] = useState(false);
  const [isSaving, setIsSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const itemsPostingDate = isCorrection && editPosting ? postingDate : undefined;
  const itemsPostingTime = itemsPostingDate ? postingTime : undefined;

  useEffect(() => {
    if (!department) return;
    let cancelled = false;
    setItemsLoaded(false);
    setError(null);
    departmentStockEntryService
      .getItems(department, itemsPostingDate, itemsPostingTime)
      .then((rows) => {
        if (cancelled) return;
        setItems(rows);
        setItemsLoaded(true);
      })
      .catch((err) => {
        if (cancelled) return;
        setItems([]);
        setError(parseFrappeError(err, __('Unable to load the items of this department.')));
      });
    return () => {
      cancelled = true;
    };
  }, [department, itemsPostingDate, itemsPostingTime]);

  const entries = useMemo(() => collectEntries(items, values), [items, values]);
  const totalValue = useMemo(
    () =>
      items
        .filter((item) => entries.some((entry) => entry.item_code === item.item_code))
        .reduce((sum, item) => sum + rowValue(kind, item, values[item.item_code]), 0),
    [items, entries, values, kind]
  );
  const missingDraftItems = itemsLoaded
    ? (draft?.items ?? []).filter((row) => !items.some((item) => item.item_code === row.item_code))
    : [];

  const warehouse = departments.find((row) => row.name === department)?.warehouse;

  const changeDepartment = (next: string) => {
    setDepartment(next);
    setItems([]);
    setItemsLoaded(false);
    setValues({});
    setIsConfirming(false);
  };

  const findProblem = (): string | null => {
    if (!department) return __('Select a department.');
    if (!isCorrection && !reasonCategory) return __('Select a reason.');
    if (entries.length === 0) {
      return isCorrection ? __('Enter the counted quantity of at least one item.') : __('Enter the quantity of at least one item.');
    }
    const invalid = entries.find((entry) => !isValidQuantity(kind, values[entry.item_code]));
    if (invalid) {
      const name = items.find((item) => item.item_code === invalid.item_code)?.item_name ?? invalid.item_code;
      return isCorrection
        ? __('Enter a quantity of zero or more for {0}.', [name])
        : __('Enter a quantity above zero for {0}.', [name]);
    }
    return null;
  };

  const askToSubmit = () => {
    const problem = findProblem();
    setError(problem);
    if (!problem) setIsConfirming(true);
  };

  const save = async (submit: boolean) => {
    const problem = findProblem();
    setError(problem);
    if (problem) return;
    setIsSaving(true);
    try {
      const common = { department, items: entries, name: draft?.name, submit };
      const saved = isCorrection
        ? await departmentStockEntryService.saveStockCorrection({
            ...common,
            posting_date: itemsPostingDate,
            posting_time: itemsPostingTime,
          })
        : await departmentStockEntryService.saveWastage({
            ...common,
            reason_category: reasonCategory,
            reason_notes: reasonNotes,
          });
      if (saved.status === 'Queued') {
        showToast.success(__('{0} submitted. Stock is being updated in the background.', [saved.name]));
      } else {
        showToast.success(submit ? __('{0} submitted.', [saved.name]) : __('{0} saved as draft.', [saved.name]));
      }
      onSaved();
    } catch (err) {
      setError(parseFrappeError(err, __('Unable to save this entry.')));
      setIsConfirming(false);
      setIsSaving(false);
    }
  };

  const title = isCorrection
    ? draft
      ? __('Edit Stock Correction')
      : __('Add Stock Correction')
    : draft
      ? __('Edit Wastage')
      : __('Add Wastage');

  const canSave = itemsLoaded && !isSaving;

  return (
    <Drawer
      open
      onClose={isSaving ? () => undefined : onClose}
      title={draft ? `${title}: ${draft.name}` : title}
      width="min(960px, 100vw)"
      footer={
        <>
          <span className="me-auto self-center text-xs text-muted-foreground">
            {isConfirming
              ? __('Submit now? Stock changes immediately.')
              : `${__('Items entered: {0}', [entries.length])} · ${
                  isCorrection ? __('Value difference') : __('Estimated value')
                }: ${formatCurrency(totalValue)}`}
          </span>
          {isConfirming ? (
            <>
              <Button type="button" variant="outline" onClick={() => setIsConfirming(false)} disabled={isSaving}>
                {__('Back')}
              </Button>
              <Button type="button" onClick={() => save(true)} disabled={!canSave}>
                {isSaving ? __('Submitting…') : __('Confirm submit')}
              </Button>
            </>
          ) : (
            <>
              <Button type="button" variant="outline" onClick={() => save(false)} disabled={!canSave}>
                {isSaving ? __('Saving…') : canSubmit ? __('Save draft') : __('Save')}
              </Button>
              {canSubmit && (
                <Button type="button" onClick={askToSubmit} disabled={!canSave}>
                  {__('Submit')}
                </Button>
              )}
            </>
          )}
        </>
      }
    >
      <div className="space-y-4">
        {error && (
          <Card
            role="alert"
            // Sticky: the item list is long and Submit is pressed from anywhere in it.
            className="sticky top-0 z-10 whitespace-pre-line border-destructive-tint-border bg-destructive-tint p-3 text-sm text-destructive"
          >
            {error}
          </Card>
        )}
        {missingDraftItems.length > 0 && (
          <Card className="border-warning-tint-border bg-warning-tint p-3 text-sm">
            {__('No longer in this department, and removed when you save: {0}', [
              missingDraftItems.map((item) => item.item_code).join(', '),
            ])}
          </Card>
        )}

        <div className="grid gap-3 sm:grid-cols-2">
          <label className={fieldLabel}>
            {__('Department')}
            <Select
              aria-label={__('Entry department')}
              value={department}
              placeholder={__('Select a department')}
              disabled={Boolean(draft) || isSaving}
              onChange={(event) => changeDepartment(event.target.value)}
            >
              {departments.map((row) => (
                <option key={row.name} value={row.name}>
                  {row.department_name}
                </option>
              ))}
            </Select>
          </label>
          <div className={fieldLabel}>
            {__('Warehouse')}
            <span className="flex h-9 items-center text-[13px] text-foreground">{warehouse ?? '-'}</span>
          </div>
          {draft?.correctionType && (
            <div className={`${fieldLabel} sm:col-span-2`}>
              {__('Type')}
              <span className="text-[13px] text-foreground">{__(draft.correctionType)}</span>
            </div>
          )}

          {isCorrection ? (
            <>
              <label className="flex items-center gap-2 text-xs text-muted-foreground">
                <Checkbox
                  size="sm"
                  checked={editPosting}
                  disabled={isSaving}
                  onChange={(event) => setEditPosting(event.target.checked)}
                />
                {__('Edit posting date and time')}
              </label>
              {editPosting && (
                <div className="flex gap-2">
                  <DatePicker
                    id="posting-date"
                    aria-label={__('Posting date')}
                    value={postingDate}
                    maxDate={localToday()}
                    onChange={(_id, next) => setPostingDate(next)}
                    className="w-[150px]"
                  />
                  <Input
                    type="time"
                    aria-label={__('Posting time')}
                    className="w-32"
                    value={postingTime}
                    disabled={isSaving}
                    onChange={(event) => setPostingTime(event.target.value || '00:00')}
                  />
                </div>
              )}
            </>
          ) : (
            <>
              <label className={fieldLabel}>
                {__('Reason')}
                <Select
                  aria-label={__('Reason')}
                  value={reasonCategory}
                  placeholder={__('Select a reason')}
                  disabled={isSaving}
                  onChange={(event) => setReasonCategory(event.target.value)}
                >
                  {WASTAGE_REASON_CATEGORIES.map((reason) => (
                    <option key={reason} value={reason}>
                      {__(reason)}
                    </option>
                  ))}
                </Select>
              </label>
              <label className={fieldLabel}>
                {__('Notes')}
                <Textarea
                  size="sm"
                  aria-label={__('Notes')}
                  value={reasonNotes}
                  disabled={isSaving}
                  onChange={(event) => setReasonNotes(event.target.value)}
                />
              </label>
            </>
          )}
        </div>

        {department && (
          <EntryItemsTable
            kind={kind}
            items={items}
            values={values}
            onChange={(itemCode, value) => setValues((previous) => ({ ...previous, [itemCode]: value }))}
            isLoading={!itemsLoaded && !error}
            disabled={isSaving || isConfirming}
          />
        )}
      </div>
    </Drawer>
  );
};
