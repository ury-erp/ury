import React, { useState, useEffect } from 'react';
import { useBranchContext } from '../../context/BranchContext';
import { Save, Plus, X, Eye, Edit2, ArrowLeft, Building2, UtensilsCrossed, Map, CalendarClock } from 'lucide-react';
import { Card, Button, Input, Spinner, showToast, DataTable, type DataTableColumn } from '@ury/ui';
import { Switch } from '../../components/ui/switch';
import SideDrawer from '../../components/layout/SideDrawer';
import { call, getLoggedUser } from '@ury/core';
import { dashboardService } from '../../services/dashboard';
import { SearchableSelect } from '../../components/common/SearchableSelect';
import { __ } from '../../i18n';

interface BranchData {
  name: string;
  branch?: string;
  branch_name?: string;
  company?: string;
  // List-row aliases derived from the custom_* Branch fields.
  invoice_series_prefix?: string;
  aggregator_series_prefix?: string;
  default_menu?: string;
  custom_invoice_series_prefix?: string;
  custom_aggregator_series_prefix?: string;
  custom_active_menu?: string;
  custom_default_tax_template?: string;
  custom_default_room?: string;
  custom_room_wise_menu?: number;
  custom_order_type_wise_menu?: number;
  custom_menu_for_room?: any[];
  custom_order_type_menu?: any[];
  custom_no_taxes?: number;
  custom_enable_reservation?: number;
  custom_buffer_time?: number;
  custom_grace_period?: number;
  custom_avg_table_time_last_day?: number;
  custom_avg_table_time_last_week?: number;
}

export const BranchPage: React.FC = () => {
  const { activeBranchId } = useBranchContext();
  const [branchList, setBranchList] = useState<BranchData[]>([]);
  const [selectedBranch, setSelectedBranch] = useState<BranchData | null>(null);
  const [isEditMode, setIsEditMode] = useState<boolean>(false);

  const [branchData, setBranchData] = useState<BranchData | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [saving, setSaving] = useState<boolean>(false);

  // Branch form fields
  const [branchForm, setBranchForm] = useState<Record<string, any>>({});
  // Branch POS settings form fields (series prefixes, menus, rooms, tax template)
  const [restaurantForm, setRestaurantForm] = useState<Record<string, any>>({});

  // Linked data
  const [menus, setMenus] = useState<{ name: string; menu_name?: string }[]>([]);
  const [rooms, setRooms] = useState<{ name: string; branch?: string }[]>([]);

  const [isAddDrawerOpen, setIsAddDrawerOpen] = useState(false);
  const [addForm, setAddForm] = useState({
    branchName: '', company: '', invoicePrefix: 'INV-', aggregatorPrefix: 'AGG-'
  });
  const [companies, setCompanies] = useState<any[]>([]);

  const fetchCompanies = async () => {
    try {
      const res = await call<any>('frappe.client.get_list', { doctype: 'Company', fields: ['name'] });
      setCompanies(res.message || res || []);
    } catch (e) {
      console.error('Failed to load companies', e);
    }
  };

  const fetchBranchList = async () => {
    setLoading(true);
    let list: BranchData[] = [];
    try {
      const res = await call<any>('frappe.client.get_list', {
        doctype: 'Branch',
        fields: ['name', 'branch', 'company', 'custom_invoice_series_prefix', 'custom_aggregator_series_prefix', 'custom_active_menu', 'custom_no_taxes', 'custom_enable_reservation', 'custom_buffer_time', 'custom_grace_period', 'custom_avg_table_time_last_day', 'custom_avg_table_time_last_week'],
        limit_page_length: 100
      });
      list = Array.isArray(res) ? res : (res?.message || []);
    } catch (e) {
      console.error('Failed to load branch list', e);
      try {
        const fallbackRes = await call<any>('ury.ury.api.minimal.business_setup.get_branches');
        const fallbackList = Array.isArray(fallbackRes) ? fallbackRes : (fallbackRes?.message || []);
        if (Array.isArray(fallbackList) && fallbackList.length > 0) {
          list = fallbackList.map((b: any) => ({
            name: b.id || b.name,
            branch: b.name || b.branch,
            company: b.company || '',
            invoice_series_prefix: b.invoice_series_prefix || '',
            aggregator_series_prefix: b.aggregator_series_prefix || ''
          }));
        }
      } catch (fallbackErr) {
        console.error('Fallback fetch branches failed', fallbackErr);
      }
    }

    list = list.map((b) => ({
      ...b,
      default_menu: b.custom_active_menu || b.default_menu || '',
      invoice_series_prefix: b.custom_invoice_series_prefix || b.invoice_series_prefix || '',
      aggregator_series_prefix: b.custom_aggregator_series_prefix || b.aggregator_series_prefix || '',
    }));

    setBranchList(list);
    setLoading(false);
  };

  const fetchLinkedData = async () => {
    try {
      const [menuRes, roomRes] = await Promise.all([
        dashboardService.getModuleRecords<{ name: string; menu_name?: string }>('URY Menu', 'all'),
        dashboardService.getModuleRecords<{ name: string; branch?: string }>('URY Room', 'all'),
      ]);
      setMenus(menuRes || []);
      setRooms(roomRes || []);
    } catch {
      // silently ignore
    }
  };

  useEffect(() => {
    fetchCompanies();
    fetchLinkedData();
    fetchBranchList();
  }, [activeBranchId]);

  const fetchDetails = async (branchName: string) => {
    setLoading(true);
    try {
      // Fetch Branch doc
      const branchRes = await call<any>('frappe.client.get', {
        doctype: 'Branch',
        name: branchName,
      });
      const branch = branchRes.message || branchRes;
      setBranchData(branch);

      setBranchForm({
        branch_name: branch.branch_name || branch.name || '',
        custom_no_taxes: branch.custom_no_taxes || 0,
        custom_enable_reservation: branch.custom_enable_reservation ? 1 : 0,
        custom_buffer_time: branch.custom_buffer_time ?? '',
        custom_grace_period: branch.custom_grace_period ?? '',
        custom_avg_table_time_last_day: branch.custom_avg_table_time_last_day ?? '',
        custom_avg_table_time_last_week: branch.custom_avg_table_time_last_week ?? '',
      });
      setRestaurantForm({
        invoice_series_prefix: branch.custom_invoice_series_prefix || '',
        aggregator_series_prefix: branch.custom_aggregator_series_prefix || '',
        active_menu: branch.custom_active_menu || '',
        default_room: branch.custom_default_room || '',
        room_wise_menu: branch.custom_room_wise_menu || 0,
        order_type_wise_menu: branch.custom_order_type_wise_menu || 0,
        menu_for_room: branch.custom_menu_for_room || [],
        order_type_menu: branch.custom_order_type_menu || [],
        default_tax_template: branch.custom_default_tax_template || '',
      });
    } catch (err) {
      console.error('Failed to fetch branch details:', err);
    } finally {
      setLoading(false);
    }
  };

  const handleBranchView = (branch: BranchData) => {
    setIsEditMode(false);
    setSelectedBranch(branch);
    fetchDetails(branch.name);
  };

  const handleBranchEdit = (branch: BranchData) => {
    setIsEditMode(true);
    setSelectedBranch(branch);
    fetchDetails(branch.name);
  };

  // Small, safe stand-in for a backend after_insert hook: lets a branch that has
  // no room yet (typically a Branch created directly in Desk, since room creation
  // today only happens client-side in handleAddBranch) get a default room without
  // leaving the page.
  const handleCreateDefaultRoom = async () => {
    if (!selectedBranch) return;
    setSaving(true);
    try {
      const roomName = 'Main Dining';
      await call('frappe.client.insert', {
        doc: {
          doctype: 'URY Room',
          name: roomName,
          branch: selectedBranch.name,
        },
      });
      showToast.success(__('Default room created'));
      await fetchLinkedData();
    } catch (err: any) {
      showToast.error(err.message || __('Failed to create default room'));
    } finally {
      setSaving(false);
    }
  };

  const handleAddBranch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!addForm.branchName || !addForm.branchName.trim()) {
      showToast.error(__('Branch Name is required'));
      return;
    }
    setSaving(true);
    try {
      // Determine valid user reference for mandatory Branch.user child table
      let currentUser = (window as any).frappe?.session?.user;
      if (!currentUser || currentUser === 'Guest') {
        try {
          currentUser = await getLoggedUser();
        } catch {
          // ignore
        }
      }
      if (!currentUser || currentUser === 'Guest') {
        const userList = await call<any>('frappe.client.get_list', {
          doctype: 'User',
          filters: [['enabled', '=', 1], ['name', 'not in', ['Guest']]],
          fields: ['name'],
          limit_page_length: 1
        });
        const list = userList.message || userList;
        if (list && list.length > 0) {
          currentUser = list[0].name;
        } else {
          currentUser = 'Administrator';
        }
      }

      if (!currentUser) {
        showToast.error(__('Could not determine a valid user for Branch creation'));
        setSaving(false);
        return;
      }

      await call('frappe.client.insert', {
        doc: {
          doctype: 'Branch',
          branch: addForm.branchName,
          company: addForm.company || undefined,
          custom_invoice_series_prefix: addForm.invoicePrefix,
          custom_aggregator_series_prefix: addForm.aggregatorPrefix,
          user: [{ user: currentUser }]
        }
      });
      const roomName = 'Main Dining';
      await call('frappe.client.insert', {
        doc: {
          doctype: 'URY Room',
          name: roomName,
          branch: addForm.branchName
        }
      });
      // The room links back to the branch, so it can only be set as the default after it exists.
      await call('frappe.client.set_value', {
        doctype: 'Branch',
        name: addForm.branchName,
        fieldname: { custom_default_room: roomName },
      });
      showToast.success(__('Branch created successfully'));
      setIsAddDrawerOpen(false);
      fetchBranchList();
      fetchLinkedData();
    } catch (err: any) {
      showToast.error(err.message || __('Failed to create Branch'));
    } finally {
      setSaving(false);
    }
  };

  const handleSave = async () => {
    if (!selectedBranch) return;

    if ((!restaurantForm.invoice_series_prefix || !restaurantForm.invoice_series_prefix.trim())) {
      showToast.error(__('Invoice Series Prefix is required'));
      return;
    }

    const roomRows = (rows: any[] | undefined) =>
      (rows || []).map((row: any) => ({ room: row.room || '', menu: row.menu || '' }));
    const orderTypeRows = (rows: any[] | undefined) =>
      (rows || []).map((row: any) => ({ order_type: row.order_type || '', menu: row.menu || '' }));

    const original = {
      branch_name: (selectedBranch.branch_name || selectedBranch.name || '').trim(),
      custom_no_taxes: branchData?.custom_no_taxes ? 1 : 0,
      custom_enable_reservation: branchData?.custom_enable_reservation ? 1 : 0,
      custom_buffer_time: branchData?.custom_buffer_time != null ? Number(branchData.custom_buffer_time) : 0,
      custom_grace_period: branchData?.custom_grace_period != null ? Number(branchData.custom_grace_period) : 0,
      custom_avg_table_time_last_day: branchData?.custom_avg_table_time_last_day != null ? Number(branchData.custom_avg_table_time_last_day) : 0,
      custom_avg_table_time_last_week: branchData?.custom_avg_table_time_last_week != null ? Number(branchData.custom_avg_table_time_last_week) : 0,
      invoice_series_prefix: (branchData?.custom_invoice_series_prefix || '').trim(),
      aggregator_series_prefix: (branchData?.custom_aggregator_series_prefix || '').trim(),
      active_menu: branchData?.custom_active_menu || '',
      default_room: branchData?.custom_default_room || '',
      room_wise_menu: branchData?.custom_room_wise_menu ? 1 : 0,
      menu_for_room: roomRows(branchData?.custom_menu_for_room),
      order_type_wise_menu: branchData?.custom_order_type_wise_menu ? 1 : 0,
      order_type_menu: orderTypeRows(branchData?.custom_order_type_menu),
      default_tax_template: (branchData?.custom_default_tax_template || '').trim(),
    };

    const current = {
      branch_name: (branchForm.branch_name || '').trim(),
      custom_no_taxes: branchForm.custom_no_taxes ? 1 : 0,
      custom_enable_reservation: branchForm.custom_enable_reservation ? 1 : 0,
      custom_buffer_time: branchForm.custom_buffer_time != null && branchForm.custom_buffer_time !== '' ? Number(branchForm.custom_buffer_time) : 0,
      custom_grace_period: branchForm.custom_grace_period != null && branchForm.custom_grace_period !== '' ? Number(branchForm.custom_grace_period) : 0,
      custom_avg_table_time_last_day: branchData?.custom_avg_table_time_last_day != null ? Number(branchData.custom_avg_table_time_last_day) : 0,
      custom_avg_table_time_last_week: branchData?.custom_avg_table_time_last_week != null ? Number(branchData.custom_avg_table_time_last_week) : 0,
      invoice_series_prefix: (restaurantForm.invoice_series_prefix || '').trim(),
      aggregator_series_prefix: (restaurantForm.aggregator_series_prefix || '').trim(),
      active_menu: restaurantForm.active_menu || '',
      default_room: restaurantForm.default_room || '',
      room_wise_menu: restaurantForm.room_wise_menu ? 1 : 0,
      menu_for_room: roomRows(restaurantForm.menu_for_room),
      order_type_wise_menu: restaurantForm.order_type_wise_menu ? 1 : 0,
      order_type_menu: orderTypeRows(restaurantForm.order_type_menu),
      default_tax_template: (restaurantForm.default_tax_template || '').trim(),
    };

    if (JSON.stringify(original) === JSON.stringify(current)) {
      showToast.warning(__('No changes in document'));
      return;
    }

    setSaving(true);
    try {
      let currentBranchName = selectedBranch.name;
      let baseDoc: any = branchData;
      if (branchForm.branch_name && branchForm.branch_name.trim() !== selectedBranch.name) {
        const newBranchName = branchForm.branch_name.trim();
        await call('frappe.client.rename_doc', {
          doctype: 'Branch',
          old_name: selectedBranch.name,
          new_name: newBranchName,
        });
        currentBranchName = newBranchName;
        // Re-read so the save below carries the renamed doc's current timestamp.
        const renamedRes = await call<any>('frappe.client.get', { doctype: 'Branch', name: currentBranchName });
        baseDoc = renamedRes.message || renamedRes;
      }

      // Save the full Branch doc (as fetched by frappe.client.get) so the mandatory
      // `user` child table is carried through untouched while the menu/room child
      // tables are replaced.
      await call('frappe.client.save', {
        doc: {
          ...baseDoc,
          name: currentBranchName,
          branch: currentBranchName,
          custom_no_taxes: current.custom_no_taxes,
          custom_enable_reservation: current.custom_enable_reservation,
          custom_buffer_time: current.custom_buffer_time,
          custom_grace_period: current.custom_grace_period,
          custom_invoice_series_prefix: restaurantForm.invoice_series_prefix,
          custom_aggregator_series_prefix: restaurantForm.aggregator_series_prefix,
          custom_active_menu: restaurantForm.active_menu || null,
          custom_default_room: restaurantForm.default_room || null,
          custom_room_wise_menu: current.room_wise_menu,
          custom_order_type_wise_menu: current.order_type_wise_menu,
          custom_menu_for_room: restaurantForm.menu_for_room || [],
          custom_order_type_menu: restaurantForm.order_type_menu || [],
          custom_default_tax_template: restaurantForm.default_tax_template || null,
        },
      });
      showToast.success(__('Branch saved successfully'));
      await fetchDetails(currentBranchName);
      await fetchBranchList();
      setIsEditMode(false); // Return to read-only View Mode after successful save
    } catch (err: any) {
      showToast.error(err.message || __('Failed to update branch settings'));
    } finally {
      setSaving(false);
    }
  };

  // Render Branch Detail View
  if (selectedBranch) {
    return (
      <div className="space-y-6">
        {/* Navigation & Action Header */}
        <div className="flex flex-col md:flex-row items-start md:items-center justify-between gap-4 pb-4 border-b border-border">
          <div className="flex items-center gap-3">
            <Button
              variant="outline"
              onClick={() => setSelectedBranch(null)}
              className="text-foreground hover:text-primary flex items-center gap-1.5 shadow-2xs"
            >
              <ArrowLeft className="w-4 h-4 rtl:-scale-x-100" />
              <span>{__('Back')}</span>
            </Button>
            <div className="h-5 w-px bg-muted" />
            <div>
              <h2 className="text-lg font-bold text-foreground">{__('Branch:')} {selectedBranch.branch_name || selectedBranch.name}</h2>
              <p className="text-xs text-muted-foreground">
                {__('Company:')} {branchData?.company || __('Not specified')}
              </p>
            </div>
          </div>

          {isEditMode ? (
            <Button
              type="button"
              onClick={() => handleSave()}
              disabled={saving}
              className="w-24 h-9 bg-primary hover:bg-primary/90 text-white font-semibold flex items-center justify-center shadow-xs shrink-0 rounded-md"
            >
              <Save className="w-4 h-4 me-1.5 shrink-0" />
              <span>{__('Save')}</span>
            </Button>
          ) : (
            <Button
              type="button"
              onClick={() => setIsEditMode(true)}
              className="w-24 h-9 bg-primary hover:bg-primary/90 text-white font-semibold flex items-center justify-center shadow-xs shrink-0 rounded-md"
            >
              <Edit2 className="w-4 h-4 me-1.5 shrink-0" />
              <span>{__('Edit')}</span>
            </Button>
          )}
        </div>

        {/* Unified Branch Details Container */}
        {loading ? (
          <div className="py-16 flex items-center justify-center bg-card rounded-lg border border-border">
            <Spinner className="w-8 h-8 text-primary" />
          </div>
        ) : (
          <Card className="p-6 rounded-lg border border-border bg-card shadow-sm space-y-8">
            {/* BRANCH INFO SUBSECTION */}
            <div>
              <div className="flex items-center gap-2.5 pb-2 border-b border-border mb-4">
                <div className="w-7 h-7 rounded-md bg-primary/10 text-primary flex items-center justify-center shrink-0">
                  <Building2 className="w-4 h-4" />
                </div>
                <h3 className="text-xs font-bold text-foreground uppercase tracking-wider">
                  {__('Branch Info')}
                </h3>
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                <div className="space-y-2">
                  <label className="text-sm font-medium text-foreground">{__('Branch Name')}</label>
                  <Input
                    value={branchForm.branch_name || ''}
                    onChange={(e) => setBranchForm(p => ({ ...p, branch_name: e.target.value }))}
                    disabled={!isEditMode}
                    className="rounded-lg"
                  />
                </div>
              </div>
            </div>

            {/* RESTAURANT INFO / FISCAL IDENTIFICATION SUBSECTION */}
            <div>
              <h3 className="text-xs font-bold text-foreground uppercase tracking-wider mb-4 pb-2 border-b border-border">
                {__('Fiscal & Operational Identification')}
              </h3>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                <div className="space-y-2">
                  <label className="text-sm font-medium text-foreground">{__('Invoice Series Prefix')} <span className="text-red-500">*</span></label>
                  <Input
                    value={restaurantForm.invoice_series_prefix || ''}
                    onChange={(e) => setRestaurantForm(p => ({ ...p, invoice_series_prefix: e.target.value }))}
                    className="rounded-lg"
                    disabled={!isEditMode}
                    placeholder={__('e.g. INV-')}
                  />
                </div>
                <div className="space-y-2">
                  <label className="text-sm font-medium text-foreground">{__('Aggregator Series Prefix')}</label>
                  <Input
                    value={restaurantForm.aggregator_series_prefix || ''}
                    onChange={(e) => setRestaurantForm(p => ({ ...p, aggregator_series_prefix: e.target.value }))}
                    className="rounded-lg"
                    disabled={!isEditMode}
                    placeholder={__('e.g. AGG-')}
                  />
                </div>
                <div className="space-y-2">
                  <label className="text-sm font-medium text-foreground">{__('Default Tax Template')}</label>
                  <Input
                    value={restaurantForm.default_tax_template || ''}
                    onChange={(e) => setRestaurantForm(p => ({ ...p, default_tax_template: e.target.value }))}
                    className="rounded-lg"
                    disabled={!isEditMode}
                    placeholder={__('e.g. GST 5% - Restaurant')}
                  />
                </div>
              </div>
            </div>

            {/* MENU SUBSECTION */}
            <div>
              <div className="flex items-center gap-2.5 pb-2 border-b border-border mb-4">
                <div className="w-7 h-7 rounded-md bg-primary/10 text-primary flex items-center justify-center shrink-0">
                  <UtensilsCrossed className="w-4 h-4" />
                </div>
                <h3 className="text-xs font-bold text-foreground uppercase tracking-wider">
                  {__('Menu')}
                </h3>
              </div>
              {(
                <div className="space-y-4">
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    <div className="space-y-2">
                      <label className="text-sm font-medium text-foreground">{__('Default Menu (Active Menu)')}</label>
                      <SearchableSelect
                        id="active_menu"
                        value={restaurantForm.active_menu || ''}
                        onChange={(_, val) => setRestaurantForm(p => ({ ...p, active_menu: val }))}
                        options={[
                          { value: '', label: __('None') },
                          ...menus.map((m) => ({ value: m.name, label: m.menu_name || m.name }))
                        ]}
                        disabled={!isEditMode}
                        placeholder={__('None')}
                      />
                    </div>
                    <div className="flex items-center gap-2 pt-6">
                      <Switch
                        id="room_wise_menu"
                        checked={!!restaurantForm.room_wise_menu}
                        onCheckedChange={(checked) => {
                          setRestaurantForm((p: Record<string, any>) => {
                            const updated: Record<string, any> = { ...p, room_wise_menu: checked ? 1 : 0 };
                            if (checked && (!updated.menu_for_room || updated.menu_for_room.length === 0)) {
                              updated.menu_for_room = [{ room: '', menu: '' }];
                            }
                            return updated;
                          });
                        }}
                        disabled={!isEditMode}
                      />
                      <label htmlFor="room_wise_menu" className="text-sm font-medium text-foreground cursor-pointer">
                        {__('Room Wise Menu')}
                      </label>
                    </div>
                  </div>
                  {!!restaurantForm.room_wise_menu && (restaurantForm.menu_for_room || []).length > 0 && (
                    <div className="mt-3">
                      {(() => {
                        const rows = (restaurantForm.menu_for_room || []).map((r: any, idx: number) => ({ ...r, _idx: idx }));
                        const columns: DataTableColumn<any>[] = [
                          {
                            key: 'room',
                            header: __('Room'),
                            render: (row) => (
                              <SearchableSelect
                                id={`room_${row._idx}`}
                                value={row.room || row.ury_room || ''}
                                onChange={(_, val) => {
                                  const newRows = [...restaurantForm.menu_for_room];
                                  newRows[row._idx].room = val;
                                  newRows[row._idx].ury_room = val;
                                  setRestaurantForm({...restaurantForm, menu_for_room: newRows});
                                }}
                                options={[
                                  { value: '', label: __('Select Room') },
                                  ...rooms.map(r => ({ value: r.name, label: r.name }))
                                ]}
                                disabled={!isEditMode}
                                placeholder={__('Select Room')}
                              />
                            )
                          },
                          {
                            key: 'menu',
                            header: __('Menu'),
                            render: (row) => (
                              <div className="flex items-center gap-2">
                                <div className="flex-1">
                                  <SearchableSelect
                                    id={`menu_${row._idx}`}
                                    value={row.menu || row.ury_menu || ''}
                                    onChange={(_, val) => {
                                      const newRows = [...restaurantForm.menu_for_room];
                                      newRows[row._idx].menu = val;
                                      newRows[row._idx].ury_menu = val;
                                      setRestaurantForm({...restaurantForm, menu_for_room: newRows});
                                    }}
                                    options={[
                                      { value: '', label: __('Select Menu') },
                                      ...menus.map(m => ({ value: m.name, label: m.menu_name || m.name }))
                                    ]}
                                    disabled={!isEditMode}
                                    placeholder={__('Select Menu')}
                                  />
                                </div>
                                {isEditMode && (
                                  <button type="button" className="text-muted-foreground hover:text-red-500 shrink-0" onClick={() => {
                                    const newRows = restaurantForm.menu_for_room.filter((_:any, i:number) => i !== row._idx);
                                    setRestaurantForm({...restaurantForm, menu_for_room: newRows});
                                  }}><X className="w-4 h-4" /></button>
                                )}
                              </div>
                            )
                          },
                        ];
                        return (
                          <>
                            <DataTable columns={columns} rows={rows} />
                            {isEditMode && (
                              <div className="mt-2">
                                <Button type="button" variant="ghost" className="text-primary text-xs" onClick={() => {
                                  setRestaurantForm({...restaurantForm, menu_for_room: [...(restaurantForm.menu_for_room || []), {room: '', menu: ''}]});
                                }}>{__('+ Add Row')}</Button>
                              </div>
                            )}
                          </>
                        );
                      })()}
                    </div>
                  )}
                </div>
              )}
            </div>

            {/* ROOM SUBSECTION */}
            <div>
              <div className="flex items-center gap-2.5 pb-2 border-b border-border mb-4">
                <div className="w-7 h-7 rounded-md bg-primary/10 text-primary flex items-center justify-center shrink-0">
                  <Map className="w-4 h-4" />
                </div>
                <h3 className="text-xs font-bold text-foreground uppercase tracking-wider">
                  {__('Room')}
                </h3>
              </div>
              {(
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <div className="space-y-2">
                    <label className="text-sm font-medium text-foreground">{__('Default Room')}</label>
                    <SearchableSelect
                      id="default_room"
                      value={restaurantForm.default_room || ''}
                      onChange={(_, val) => setRestaurantForm(p => ({ ...p, default_room: val }))}
                      options={[
                        { value: '', label: __('None') },
                        ...rooms.map((r) => ({ value: r.name, label: r.name }))
                      ]}
                      disabled={!isEditMode}
                      placeholder={__('None')}
                    />
                  </div>
                  <div className="flex items-center gap-2 pt-6">
                    <Switch
                      id="order_type_wise_menu"
                      checked={!!restaurantForm.order_type_wise_menu}
                      onCheckedChange={(checked) => {
                        setRestaurantForm((p: Record<string, any>) => {
                          const updated: Record<string, any> = { ...p, order_type_wise_menu: checked ? 1 : 0 };
                          if (checked && (!updated.order_type_menu || updated.order_type_menu.length === 0)) {
                            updated.order_type_menu = [{ order_type: '', menu: '' }];
                          }
                          return updated;
                        });
                      }}
                      disabled={!isEditMode}
                    />
                    <label htmlFor="order_type_wise_menu" className="text-sm font-medium text-foreground cursor-pointer">
                      {__('Order Type Wise Menu')}
                    </label>
                  </div>
                </div>
              )}
              {isEditMode && rooms.filter((r) => r.branch === selectedBranch?.name).length === 0 && (
                <div className="flex items-center gap-3 mt-4">
                  <p className="text-sm text-muted-foreground">{__('This branch has no room yet.')}</p>
                  <Button type="button" variant="outline" onClick={handleCreateDefaultRoom} disabled={saving}>
                    {__('Create Default Room')}
                  </Button>
                </div>
              )}
            </div>

            {/* ORDER TYPE MENU SUBSECTION */}
            <div>
              {(
                <div className="space-y-4">
                  {!!restaurantForm.order_type_wise_menu && (restaurantForm.order_type_menu || []).length > 0 && (
                    <div className="mt-3">
                      {(() => {
                        const rows = (restaurantForm.order_type_menu || []).map((r: any, idx: number) => ({ ...r, _idx: idx }));
                        const columns: DataTableColumn<any>[] = [
                          {
                            key: 'order_type',
                            header: __('Order Type'),
                            render: (row) => (
                              <Input disabled={!isEditMode} className="w-full text-xs" placeholder={__('e.g. Dine In')} value={row.order_type || ''} onChange={e => {
                                const newRows = [...restaurantForm.order_type_menu];
                                newRows[row._idx].order_type = e.target.value;
                                setRestaurantForm({...restaurantForm, order_type_menu: newRows});
                              }} />
                            )
                          },
                          {
                            key: 'menu',
                            header: __('Menu'),
                            render: (row) => (
                              <div className="flex items-center gap-2">
                                <div className="flex-1">
                                  <SearchableSelect
                                    id={`order_type_menu_${row._idx}`}
                                    value={row.menu || row.ury_menu || ''}
                                    onChange={(_, val) => {
                                      const newRows = [...restaurantForm.order_type_menu];
                                      newRows[row._idx].menu = val;
                                      newRows[row._idx].ury_menu = val;
                                      setRestaurantForm({...restaurantForm, order_type_menu: newRows});
                                    }}
                                    options={[
                                      { value: '', label: __('Select Menu') },
                                      ...menus.map(m => ({ value: m.name, label: m.menu_name || m.name }))
                                    ]}
                                    disabled={!isEditMode}
                                    placeholder={__('Select Menu')}
                                  />
                                </div>
                                {isEditMode && (
                                  <button type="button" className="text-muted-foreground hover:text-red-500 shrink-0" onClick={() => {
                                    const newRows = restaurantForm.order_type_menu.filter((_:any, i:number) => i !== row._idx);
                                    setRestaurantForm({...restaurantForm, order_type_menu: newRows});
                                  }}><X className="w-4 h-4" /></button>
                                )}
                              </div>
                            )
                          },
                        ];
                        return (
                          <>
                            <DataTable columns={columns} rows={rows} />
                            {isEditMode && (
                              <div className="mt-2">
                                <Button type="button" variant="ghost" className="text-primary text-xs" onClick={() => {
                                  setRestaurantForm({...restaurantForm, order_type_menu: [...(restaurantForm.order_type_menu || []), {order_type: '', menu: ''}]});
                                }}>{__('+ Add Row')}</Button>
                              </div>
                            )}
                          </>
                        );
                      })()}
                    </div>
                  )}
                </div>
              )}
            </div>

            {/* RESERVATION SETTINGS SUBSECTION */}
            <div>
              <div className="flex items-center gap-2.5 pb-2 border-b border-gray-100 mb-4">
                <div className="w-7 h-7 rounded-md bg-primary/10 text-primary flex items-center justify-center shrink-0">
                  <CalendarClock className="w-4 h-4" />
                </div>
                <h3 className="text-xs font-bold text-gray-700 uppercase tracking-wider">
                  {__('Reservation Settings')}
                </h3>
              </div>

              <div className="space-y-6">
                <div className="flex items-center gap-2">
                  <Switch
                    id="custom_enable_reservation"
                    checked={!!branchForm.custom_enable_reservation}
                    onCheckedChange={(checked) =>
                      setBranchForm((p) => ({ ...p, custom_enable_reservation: checked ? 1 : 0 }))
                    }
                    disabled={!isEditMode}
                  />
                  <label
                    htmlFor="custom_enable_reservation"
                    className="text-sm font-medium text-gray-700 cursor-pointer"
                  >
                    {__('Enable Reservation')}
                  </label>
                </div>

                {!!branchForm.custom_enable_reservation && (
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                    <div className="space-y-2">
                      <label className="text-sm font-medium text-gray-700">{__('Pre-Reservation Time (mins)')}</label>
                      <p className="text-xs text-gray-500">
                        {__('Keep the table free for the reservation this many minutes before the booking time.')}
                      </p>
                      <Input
                        type="number"
                        value={branchForm.custom_buffer_time ?? ''}
                        onChange={(e) =>
                          setBranchForm((p) => ({ ...p, custom_buffer_time: e.target.value }))
                        }
                        disabled={!isEditMode}
                        className="rounded-lg"
                        placeholder="30"
                      />
                    </div>

                    <div className="space-y-2">
                      <label className="text-sm font-medium text-gray-700">{__('Grace Period (Minutes)')}</label>
                      <p className="text-xs text-gray-500">
                        {__('Allow the customer this many extra minutes to arrive after the booking time.')}
                      </p>
                      <Input
                        type="number"
                        value={branchForm.custom_grace_period ?? ''}
                        onChange={(e) =>
                          setBranchForm((p) => ({ ...p, custom_grace_period: e.target.value }))
                        }
                        disabled={!isEditMode}
                        className="rounded-lg"
                        placeholder="15"
                      />
                    </div>

                    <div className="space-y-2">
                      <label className="text-sm font-medium text-gray-700">
                        {__('Average Table Time - Last Day (Minutes)')}
                      </label>
                      <Input
                        value={branchForm.custom_avg_table_time_last_day ?? ''}
                        readOnly
                        disabled
                        className="rounded-lg bg-gray-50 text-gray-700 cursor-not-allowed"
                        placeholder="0.00"
                      />
                    </div>

                    <div className="space-y-2">
                      <label className="text-sm font-medium text-gray-700">
                        {__('Average Table Time - Last Week (Minutes)')}
                      </label>
                      <Input
                        value={branchForm.custom_avg_table_time_last_week ?? ''}
                        readOnly
                        disabled
                        className="rounded-lg bg-gray-50 text-gray-700 cursor-not-allowed"
                        placeholder="0.00"
                      />
                    </div>
                  </div>
                )}
              </div>
            </div>
          </Card>
        )}
      </div>
    );
  }

  // Render Main Branch List View
  return (
    <div className="space-y-6">
      {/* Toolbar */}
      <div className="flex flex-col md:flex-row items-center justify-end gap-4 pb-3 border-b border-border -mx-6 px-6 -mt-6 pt-6">
        <Button
          onClick={() => setIsAddDrawerOpen(true)}
          className="bg-primary hover:bg-primary/90 text-white font-semibold flex items-center gap-1.5 shadow-xs"
        >
          <Plus className="w-4 h-4" />
          <span>{__('Add Branch')}</span>
        </Button>
      </div>

      {/* Branch List Table */}
      {loading ? (
        <div className="py-16 flex items-center justify-center bg-card rounded-lg border border-border">
          <Spinner className="w-8 h-8 text-primary" />
        </div>
      ) : branchList.length === 0 ? (
        <Card className="p-12 flex flex-col items-center justify-center text-center rounded-lg border border-border shadow-sm bg-card">
          <div className="w-12 h-12 rounded-full bg-primary/10 flex items-center justify-center mb-4">
            <Building2 className="w-6 h-6 text-primary" />
          </div>
          <h3 className="text-lg font-semibold text-foreground mb-1">{__('No Branch Configured')}</h3>
          <p className="text-muted-foreground mb-6 max-w-sm">
            {__('Create a Branch to manage restaurant settings and menus.')}
          </p>
          <Button
            onClick={() => setIsAddDrawerOpen(true)}
            className="bg-primary hover:bg-primary/90 text-white font-semibold flex items-center gap-1.5 shadow-xs"
          >
            <Plus className="w-4 h-4" />
            <span>{__('Add Branch')}</span>
          </Button>
        </Card>
      ) : (
        <>
          {branchList.length > 0 && (
            <>
              {(() => {
                const columns: DataTableColumn<BranchData>[] = [
                  {
                    key: 'branch',
                    header: __('Branch'),
                    render: (row) => <span className="font-semibold text-foreground">{row.branch || row.branch_name || row.name}</span>
                  },
                  {
                    key: 'invoice_series_prefix',
                    header: __('Invoice Prefix'),
                    render: (row) => <span className="font-mono text-xs text-foreground">{row.invoice_series_prefix || '-'}</span>
                  },
                  {
                    key: 'aggregator_series_prefix',
                    header: __('Aggregator Prefix'),
                    render: (row) => <span className="font-mono text-xs text-foreground">{row.aggregator_series_prefix || '-'}</span>
                  },
                  {
                    key: 'company',
                    header: __('Company'),
                    render: (row) => <span className="text-xs text-foreground">{row.company || '-'}</span>
                  },
                  { key: 'default_menu', header: __('Default Menu'), render: (row) => row.default_menu || '-' },
                  {
                    key: 'actions',
                    header: __('Actions'),
                    align: 'right',
                    render: (row) => (
                      <div className="flex items-center justify-end gap-1">
                        <Button
                          variant="ghost"
                          onClick={() => handleBranchView(row)}
                          className="text-muted-foreground hover:text-primary p-1.5 h-8 w-8"
                          title={__('View Branch')}
                        >
                          <Eye className="w-4 h-4" />
                        </Button>
                        <Button
                          variant="ghost"
                          onClick={() => handleBranchEdit(row)}
                          className="text-muted-foreground hover:text-primary p-1.5 h-8 w-8"
                          title={__('Edit Branch')}
                        >
                          <Edit2 className="w-4 h-4" />
                        </Button>
                      </div>
                    )
                  },
                ];
                return <DataTable columns={columns} rows={branchList} />;
              })()}
            </>
          )}
        </>
      )}

      {/* Add Branch Drawer */}
      <SideDrawer
        isOpen={isAddDrawerOpen}
        onClose={() => setIsAddDrawerOpen(false)}
        title={__('Add Branch')}
      >
        <form onSubmit={handleAddBranch} className="space-y-6 text-sm">
          <div>
            <label className="block font-semibold text-foreground mb-1.5">{__('Branch Name')} <span className="text-red-500">*</span></label>
            <Input required value={addForm.branchName} onChange={e => setAddForm({...addForm, branchName: e.target.value})} placeholder={__('e.g. Main Branch')} />
          </div>
          <div>
            <label className="block font-semibold text-foreground mb-1.5">{__('Company')} <span className="text-red-500">*</span></label>
            <SearchableSelect
              id="add_branch_company"
              value={addForm.company}
              onChange={(_, val) => setAddForm({...addForm, company: val})}
              options={[
                { value: '', label: __('Select Company') },
                ...companies.map((c: any) => ({ value: c.name, label: c.name }))
              ]}
              placeholder={__('Select Company')}
            />
          </div>
          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="block font-semibold text-foreground mb-1.5">{__('Invoice Prefix')} <span className="text-red-500">*</span></label>
              <Input required value={addForm.invoicePrefix} onChange={e => setAddForm({...addForm, invoicePrefix: e.target.value})} />
            </div>
            <div>
              <label className="block font-semibold text-foreground mb-1.5">{__('Aggregator Prefix')} <span className="text-red-500">*</span></label>
              <Input required value={addForm.aggregatorPrefix} onChange={e => setAddForm({...addForm, aggregatorPrefix: e.target.value})} />
            </div>
          </div>
          <div className="pt-6 flex justify-end gap-3 border-t border-border">
            <Button type="button" variant="outline" onClick={() => setIsAddDrawerOpen(false)}>{__('Cancel')}</Button>
            <Button type="submit" disabled={saving} className="bg-primary hover:bg-primary/90 text-white">
              {__('Save')}
            </Button>
          </div>
        </form>
      </SideDrawer>
    </div>
  );
};

export default BranchPage;
