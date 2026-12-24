import React, { useCallback, useEffect, useState } from 'react';
import { Button, Checkbox, Input, Spinner, messageToPlainText, showToast } from '@ury/ui';
import { call } from '@ury/core';
import { __ } from '../../i18n';

export const PRODUCTION_BLOCK_DOCTYPE = 'URY Production Block';

const BLOCK_FIELDS = [
  'name',
  'block_name',
  'due_time',
  'sequence',
  'demand_share_percent',
  'release_lead_minutes',
  'enabled',
];

export interface ProductionBlockRecord {
  name: string;
  block_name?: string;
  due_time?: string;
  sequence?: number;
  demand_share_percent?: number | null;
  release_lead_minutes?: number | null;
  enabled?: number | boolean;
}

interface BlockForm {
  block_name: string;
  due_time: string;
  sequence: string;
  demand_share_percent: string;
  release_lead_minutes: string;
  enabled: boolean;
}

const EMPTY_FORM: BlockForm = {
  block_name: '',
  due_time: '',
  sequence: '',
  demand_share_percent: '',
  release_lead_minutes: '120',
  enabled: true,
};

interface ProductionBlocksEditorProps {
  department: string;
}

export const ProductionBlocksEditor: React.FC<ProductionBlocksEditorProps> = ({ department }) => {
  const [blocks, setBlocks] = useState<ProductionBlockRecord[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [saving, setSaving] = useState<boolean>(false);
  const [form, setForm] = useState<BlockForm>(EMPTY_FORM);
  const [editingName, setEditingName] = useState<string | null>(null);

  const fetchBlocks = useCallback(async () => {
    setLoading(true);
    try {
      const res = await call<unknown>('frappe.client.get_list', {
        doctype: PRODUCTION_BLOCK_DOCTYPE,
        fields: BLOCK_FIELDS,
        filters: { department },
        order_by: 'sequence asc',
        limit_page_length: 500,
      });
      const rows = Array.isArray(res) ? res : (res as { message?: unknown } | undefined)?.message;
      setBlocks(Array.isArray(rows) ? rows : []);
    } catch {
      setBlocks([]);
    } finally {
      setLoading(false);
    }
  }, [department]);

  useEffect(() => {
    fetchBlocks();
  }, [fetchBlocks]);

  const enabledShareTotal = blocks.reduce(
    (sum, block) => (isEnabled(block) ? sum + Number(block.demand_share_percent || 0) : sum),
    0
  );

  const resetForm = () => {
    setForm(EMPTY_FORM);
    setEditingName(null);
  };

  const startEdit = (block: ProductionBlockRecord) => {
    setEditingName(block.name);
    setForm({
      block_name: block.block_name || '',
      due_time: (block.due_time || '').slice(0, 5),
      sequence: block.sequence != null ? String(block.sequence) : '',
      demand_share_percent: block.demand_share_percent != null ? String(block.demand_share_percent) : '',
      release_lead_minutes: block.release_lead_minutes != null ? String(block.release_lead_minutes) : '',
      enabled: isEnabled(block),
    });
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    const payload = {
      block_name: form.block_name.trim(),
      due_time: form.due_time,
      sequence: Number(form.sequence),
      demand_share_percent: form.demand_share_percent === '' ? null : Number(form.demand_share_percent),
      release_lead_minutes: form.release_lead_minutes === '' ? null : Number(form.release_lead_minutes),
      enabled: form.enabled ? 1 : 0,
    };
    setSaving(true);
    try {
      if (editingName) {
        await call('frappe.client.set_value', {
          doctype: PRODUCTION_BLOCK_DOCTYPE,
          name: editingName,
          fieldname: payload,
        });
      } else {
        await call('frappe.client.insert', {
          doc: { doctype: PRODUCTION_BLOCK_DOCTYPE, department, ...payload },
        });
      }
      showToast.success(__('Production Block {0} successfully', [editingName ? 'updated' : 'added']));
      resetForm();
      await fetchBlocks();
    } catch (err) {
      console.error('Failed to save Production Block', err);
      showToast.error(errorMessageFrom(err, __('Failed to save Production Block')));
    } finally {
      setSaving(false);
    }
  };

  const toggleEnabled = async (block: ProductionBlockRecord) => {
    try {
      await call('frappe.client.set_value', {
        doctype: PRODUCTION_BLOCK_DOCTYPE,
        name: block.name,
        fieldname: { enabled: isEnabled(block) ? 0 : 1 },
      });
      await fetchBlocks();
    } catch (err) {
      showToast.error(errorMessageFrom(err, __('Failed to update Production Block')));
    }
  };

  return (
    <section className="space-y-3 text-sm">
      <div className="flex items-center justify-between gap-3">
        <h3 className="font-semibold text-foreground">{__('Production Blocks')}</h3>
        <span className="text-xs text-text-tertiary">{__('Enabled share: {0}%', [enabledShareTotal])}</span>
      </div>

      {loading ? (
        <div className="py-6 flex items-center justify-center">
          <Spinner className="w-6 h-6 text-primary" hideMessage />
        </div>
      ) : (
        <table className="w-full text-xs">
          <thead>
            <tr className="text-start text-text-tertiary border-b border-border">
              <th className="py-1.5 pe-2 font-semibold">{__('Seq')}</th>
              <th className="py-1.5 pe-2 font-semibold">{__('Block')}</th>
              <th className="py-1.5 pe-2 font-semibold">{__('Due')}</th>
              <th className="py-1.5 pe-2 font-semibold text-end">{__('Share %')}</th>
              <th className="py-1.5 pe-2 font-semibold text-end">{__('Lead min')}</th>
              <th className="py-1.5 pe-2 font-semibold">{__('Status')}</th>
              <th className="py-1.5 font-semibold">
                <span className="sr-only">{__('Actions')}</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {blocks.length === 0 ? (
              <tr>
                <td colSpan={7} className="py-3 text-text-tertiary">
                  {__('No production blocks yet. Items without a selected block produce in the first block.')}
                </td>
              </tr>
            ) : (
              blocks.map((block) => (
                <tr key={block.name} className="border-b border-border/60">
                  <td className="py-1.5 pe-2">{block.sequence}</td>
                  <td className="py-1.5 pe-2 font-semibold text-foreground">{block.block_name || block.name}</td>
                  <td className="py-1.5 pe-2">{(block.due_time || '').slice(0, 5)}</td>
                  <td className="py-1.5 pe-2 text-end">{block.demand_share_percent ?? 0}</td>
                  <td className="py-1.5 pe-2 text-end">{block.release_lead_minutes ?? '-'}</td>
                  <td className="py-1.5 pe-2">{isEnabled(block) ? __('Enabled') : __('Disabled')}</td>
                  <td className="py-1.5 text-end whitespace-nowrap">
                    <Button type="button" variant="outline" size="compactSm" onClick={() => startEdit(block)}>
                      {__('Edit')}
                    </Button>
                    <Button type="button" variant="outline" size="compactSm" className="ms-1" onClick={() => toggleEnabled(block)}>
                      {isEnabled(block) ? __('Disable') : __('Enable')}
                    </Button>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      )}

      <form onSubmit={handleSave} className="grid grid-cols-2 gap-x-3 gap-y-2 pt-3 border-t border-border">
        <div>
          <label htmlFor="block_name" className="block font-semibold text-muted-foreground mb-1">
            {__('Block Name')}
          </label>
          <Input
            id="block_name"
            value={form.block_name}
            onChange={(e) => setForm({ ...form, block_name: e.target.value })}
            required
          />
        </div>
        <div>
          <label htmlFor="block_due_time" className="block font-semibold text-muted-foreground mb-1">
            {__('Due Time')}
          </label>
          <Input
            id="block_due_time"
            type="time"
            value={form.due_time}
            onChange={(e) => setForm({ ...form, due_time: e.target.value })}
            required
          />
        </div>
        <div>
          <label htmlFor="block_sequence" className="block font-semibold text-muted-foreground mb-1">
            {__('Sequence')}
          </label>
          <Input
            id="block_sequence"
            type="number"
            min={1}
            step={1}
            value={form.sequence}
            onChange={(e) => setForm({ ...form, sequence: e.target.value })}
            required
          />
        </div>
        <div>
          <label htmlFor="block_share" className="block font-semibold text-muted-foreground mb-1">
            {__('Demand Share %')}
          </label>
          <Input
            id="block_share"
            type="number"
            min={0}
            max={100}
            step="any"
            value={form.demand_share_percent}
            onChange={(e) => setForm({ ...form, demand_share_percent: e.target.value })}
          />
        </div>
        <div>
          <label htmlFor="block_lead" className="block font-semibold text-muted-foreground mb-1">
            {__('Release Lead (min)')}
          </label>
          <Input
            id="block_lead"
            type="number"
            min={0}
            step={1}
            value={form.release_lead_minutes}
            onChange={(e) => setForm({ ...form, release_lead_minutes: e.target.value })}
          />
        </div>
        <div className="flex items-center gap-2 self-end pb-2">
          <Checkbox
            id="block_enabled"
            size="sm"
            checked={form.enabled}
            onChange={(e) => setForm({ ...form, enabled: e.target.checked })}
          />
          <label htmlFor="block_enabled" className="font-semibold text-muted-foreground">
            {__('Enabled')}
          </label>
        </div>
        <div className="col-span-2 flex justify-end gap-2">
          {editingName && (
            <Button type="button" variant="outline" onClick={resetForm} disabled={saving}>
              {__('Cancel Edit')}
            </Button>
          )}
          <Button
            type="submit"
            className="bg-primary hover:bg-primary/90 text-white disabled:opacity-50 disabled:cursor-not-allowed"
            disabled={saving}
          >
            <span>{saving ? __('Saving...') : editingName ? __('Save Block') : __('Add Block')}</span>
          </Button>
        </div>
      </form>
    </section>
  );
};

function isEnabled(block: ProductionBlockRecord): boolean {
  return Boolean(block.enabled);
}

function errorMessageFrom(err: unknown, fallback: string): string {
  const serverErr = err as { _server_messages?: string; message?: string } | null;
  if (serverErr?._server_messages) {
    try {
      const messages = JSON.parse(serverErr._server_messages);
      const lastMessage = JSON.parse(messages[messages.length - 1]);
      if (lastMessage.message) return messageToPlainText(lastMessage.message);
    } catch {
      // keep fallback
    }
    return fallback;
  }
  return serverErr?.message || fallback;
}

export default ProductionBlocksEditor;
