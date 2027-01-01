import React, { useState, useEffect } from 'react';
import { useBranchContext } from '../../context/BranchContext';
import { Printer, Shield, Settings2, Plus, X, ArrowLeft, Edit2, Eye, Layers, Save } from 'lucide-react';
import { Card, Button, Badge, Input, Spinner, showToast, DataTable, type DataTableColumn } from '@ury/ui';
import { Switch } from '../../components/ui/switch';
import { call } from '@ury/core';
import SideDrawer from '../../components/layout/SideDrawer';
import { SearchableSelect } from '../../components/common/SearchableSelect';
import { __ } from '../../i18n';

const parseFrappeError = (err: any): string => {
  let msg = err?.message || __('An error occurred');
  if (err?._server_messages) {
    try {
      const messages = JSON.parse(err._server_messages).map((m: any) => {
        const parsed = JSON.parse(m);
        return parsed.message;
      });
      if (messages.length > 0) {
        msg = messages.join(' | ');
      }
    } catch (e) {}
  } else if (err?.exc_type) {
    msg = err.exc_type;
  }
  return msg.replace(/<[^>]*>?/gm, '');
};

interface PosProfileRecord {
  name: string;
  branch?: string;
  company?: string;
  warehouse?: string;
  selling_price_list?: string;
  print_format?: string;
  custom_enable_discount?: number;
  custom_enable_kot_reprint?: number;
  custom_daily_pos_close?: number;
  validate_outdated_pos_opening?: number;
  custom_edit_order_type?: number;
  custom_enable_payment_without_printing?: number;
  paid_limit?: number;
  table_attention_time?: number;
  custom_reset_order_number_daily?: number;
  custom_visible_counters?: { pos_profile: string }[];
  custom_rooms?: { room: string }[];
  disabled?: number;
  applicable_for_users?: ApplicableUser[];
  custom_captains?: CaptainUser[];
  payments?: PaymentMode[];
}

interface PaymentMode {
  mode_of_payment?: string;
  default?: number;
}

interface ApplicableUser {
  name?: string;
  user?: string;
  default?: number;
}

interface CaptainUser {
  name?: string;
  user?: string;
}

type DetailTab = 'details' | 'print_settings' | 'users_payments';

export const PosProfilePage: React.FC = () => {
  const { activeBranchId, branches = [] } = useBranchContext();
  const [profiles, setProfiles] = useState<PosProfileRecord[]>([]);
  const [selectedProfile, setSelectedProfile] = useState<PosProfileRecord | null>(null);
  const [isEditMode, setIsEditMode] = useState<boolean>(false);
  const [loading, setLoading] = useState<boolean>(true);
  const [saving, setSaving] = useState<boolean>(false);
  const [activeDetailTab, setActiveDetailTab] = useState<DetailTab>('details');

  // Form state for selected profile editing
  const [profileForm, setProfileForm] = useState<Record<string, any>>({});
  const [originalProfileForm, setOriginalProfileForm] = useState<Record<string, any>>({});
  const [isAddDrawerOpen, setIsAddDrawerOpen] = useState(false);
  const [addForm, setAddForm] = useState({
    name: '', company: '', warehouse: '', branch: activeBranchId === 'all' ? '' : activeBranchId, custom_kot_naming_series: '',
    selling_price_list: '', print_format: '',
    applicable_for_users: [{ user: '', default: 0 }], payments: [{ mode_of_payment: '', default: 0 }]
  });
  const [options, setOptions] = useState<any>({ companies: [], warehouses: [], users: [], payments: [], rooms: [] });
  const inBranch = (r: any) => r.branch === selectedProfile?.branch;
  const otherCounters = profiles
    .filter((p) => inBranch(p) && p.name !== selectedProfile?.name && !p.disabled)
    .map((p) => p.name);
  // A disabled room shows only while it is selected, so it can be switched off.
  const branchRooms: string[] = options.rooms
    .filter((r: any) => inBranch(r) && (!r.disabled || profileForm.custom_rooms?.some((row: any) => row.room === r.name)))
    .map((r: any) => r.name);
  const [modesWithoutAccounts, setModesWithoutAccounts] = useState<Set<string>>(new Set());

  useEffect(() => {
    setAddForm(prev => ({
      ...prev,
      branch: activeBranchId === 'all' ? '' : activeBranchId
    }));
  }, [activeBranchId]);

  const openAddDrawer = () => {
    setAddForm({
      name: '',
      company: options.companies[0]?.name || '',
      warehouse: options.warehouses[0]?.name || '',
      branch: activeBranchId === 'all' ? '' : activeBranchId,
      custom_kot_naming_series: '',
      selling_price_list: '',
      print_format: '',
      applicable_for_users: [{ user: '', default: 0 }],
      payments: [{ mode_of_payment: '', default: 0 }]
    });
    setIsAddDrawerOpen(true);
  };

  const fetchOptions = async () => {
    try {
      const [companies, warehouses, users, payments, rooms] = await Promise.all([
        call<any>('frappe.client.get_list', { doctype: 'Company', fields: ['name'] }),
        call<any>('frappe.client.get_list', { doctype: 'Warehouse', fields: ['name'] }),
        call<any>('frappe.client.get_list', { doctype: 'User', filters: [['name', 'not in', ['Administrator', 'Guest']]], fields: ['name', 'full_name'], limit_page_length: 0 }),
        call<any>('frappe.client.get_list', { doctype: 'Mode of Payment', fields: ['name'] }),
        call<any>('frappe.client.get_list', { doctype: 'URY Room', fields: ['name', 'branch', 'disabled'], limit_page_length: 0 }),
      ]);
      setOptions({
        companies: companies.message || companies || [],
        warehouses: warehouses.message || warehouses || [],
        users: users.message || users || [],
        payments: payments.message || payments || [],
        rooms: rooms.message || rooms || []
      });
    } catch (e) {
      console.error('Failed to load options', e);
    }
  };

  const checkPaymentModeAccounts = async (modeNames: string[], company: string) => {
    if (!company || modeNames.length === 0) {
      setModesWithoutAccounts(new Set());
      return;
    }

    const missing = new Set<string>();
    for (const modeName of modeNames) {
      if (!modeName) continue;
      try {
        const res = await call<any>('frappe.client.get', {
          doctype: 'Mode of Payment',
          name: modeName,
        });
        const modeDoc = res.message || res;
        const accounts = modeDoc.accounts || [];
        const hasAccountForCompany = accounts.some((row: any) => row.company === company && row.default_account);
        if (!hasAccountForCompany) {
          missing.add(modeName);
        }
      } catch (e) {
        console.error(`Failed to check Mode of Payment ${modeName}:`, e);
        missing.add(modeName);
      }
    }
    setModesWithoutAccounts(missing);
  };

  const handleAddProfile = async (e: React.FormEvent) => {
    e.preventDefault();

    const hasDefaultPayment = addForm.payments.some(p => p.mode_of_payment && p.default);
    if (!hasDefaultPayment) {
      showToast.error(__('Please select a default mode of payment'));
      return;
    }

    setSaving(true);
    try {
      let defaultCurrency = '';
      let defaultCostCenter = '';
      let writeOffAccount = '';
      if (addForm.company) {
        try {
          const compDoc = await call<any>('frappe.client.get', {
            doctype: 'Company',
            name: addForm.company
          });
          const comp = compDoc.message || compDoc;
          defaultCurrency = comp.default_currency || '';
          const abbr = comp.abbr || '';
          defaultCostCenter = comp.default_cost_center || (abbr ? `Main - ${abbr}` : '');
          writeOffAccount = comp.write_off_account || (abbr ? `Write Off - ${abbr}` : '');
        } catch (e) {
          console.error("Failed to fetch company details", e);
        }

        if (!defaultCostCenter) {
           try {
             const ccList = await call<any>('frappe.client.get_list', { doctype: 'Cost Center', filters: [['company', '=', addForm.company], ['is_group', '=', 0]], limit_page_length: 1 });
             const records = ccList.message || ccList || [];
             if (records.length > 0) defaultCostCenter = records[0].name;
           } catch(e) {}
        }
        if (!writeOffAccount) {
           try {
             const accList = await call<any>('frappe.client.get_list', { doctype: 'Account', filters: [['company', '=', addForm.company], ['is_group', '=', 0]], limit_page_length: 1 });
             const records = accList.message || accList || [];
             if (records.length > 0) writeOffAccount = records[0].name;
           } catch(e) {}
        }
      }

      // ERPNext's standard POS Profile validation requires every payment mode
      // to have a company-scoped default Cash/Bank account. Ensure that before
      // insert -- otherwise saving with e.g. Cheque/Zomato/Swiggy/Direct throws
      // "Please set default Cash or Bank account in Mode of Payments ...".
      const addModeNames = addForm.payments.filter(p => p.mode_of_payment).map(p => p.mode_of_payment);
      if (addModeNames.length > 0 && addForm.company) {
        await call('ury.ury_pos.api.ensure_payment_mode_accounts', {
          modes: addModeNames,
          company: addForm.company,
        });
      }

      await call('frappe.client.insert', {
        doc: {
          doctype: 'POS Profile',
          name: addForm.name,
          pos_profile_name: addForm.name,
          company: addForm.company,
          warehouse: addForm.warehouse,
          branch: addForm.branch || undefined,
          selling_price_list: addForm.selling_price_list || 'Standard Selling',
          currency: defaultCurrency || undefined,
          cost_center: defaultCostCenter || `Main - ${addForm.company}`,
          write_off_account: writeOffAccount || `Write Off - ${addForm.company}`,
          write_off_cost_center: defaultCostCenter || `Main - ${addForm.company}`,
          print_format: addForm.print_format || undefined,
          custom_kot_naming_series: addForm.custom_kot_naming_series || undefined,
          applicable_for_users: addForm.applicable_for_users.filter(u => u.user).map(u => ({ user: u.user, default: u.default })),
          payments: addForm.payments.filter(p => p.mode_of_payment).map(p => ({ mode_of_payment: p.mode_of_payment, default: p.default }))
        }
      });
      showToast.success(__('POS Profile created successfully'));
      setIsAddDrawerOpen(false);
      fetchProfiles();
    } catch (err: any) {
      showToast.error(parseFrappeError(err) || __('Failed to create POS Profile'));
    } finally {
      setSaving(false);
    }
  };

  const fetchProfiles = async () => {
    setLoading(true);
    try {
      const list = await call<any>('frappe.client.get_list', {
        doctype: 'POS Profile',
        filters: activeBranchId !== 'all' ? [['branch', '=', activeBranchId]] : [],
        fields: ['name', 'branch', 'company', 'warehouse', 'selling_price_list', 'print_format',
          'custom_enable_discount',
          'custom_enable_kot_reprint', 'custom_daily_pos_close', 'validate_outdated_pos_opening',
          'custom_edit_order_type',
          'custom_enable_payment_without_printing',
          'paid_limit', 'table_attention_time', 'custom_reset_order_number_daily', 'disabled'],
        limit_page_length: 0,
      });
      const records = list.message || list || [];
      setProfiles(records);
    } catch {
      setProfiles([]);
    } finally {
      setLoading(false);
    }
  };

  const fetchProfileDetails = async (profileName: string) => {
    try {
      const res = await call<any>('frappe.client.get', {
        doctype: 'POS Profile',
        name: profileName,
      });
      const profile = res.message || res;
      setSelectedProfile(profile);
      const initialForm = {
        company: profile.company || '',
        warehouse: profile.warehouse || '',
        selling_price_list: profile.selling_price_list || '',
        print_format: profile.print_format || '',
        custom_enable_discount: profile.custom_enable_discount || 0,
        custom_enable_kot_reprint: profile.custom_enable_kot_reprint || 0,
        custom_daily_pos_close: profile.custom_daily_pos_close || 0,
        validate_outdated_pos_opening: profile.validate_outdated_pos_opening || 0,
        custom_edit_order_type: profile.custom_edit_order_type || 0,
        custom_enable_payment_without_printing: profile.custom_enable_payment_without_printing || 0,
        paid_limit: profile.paid_limit || '',
        table_attention_time: profile.table_attention_time || '',
        custom_reset_order_number_daily: profile.custom_reset_order_number_daily || 0,
        custom_visible_counters: profile.custom_visible_counters || [],
        custom_rooms: profile.custom_rooms || [],
        applicable_for_users: profile.applicable_for_users || [],
        custom_captains: profile.custom_captains || [],
        payments: profile.payments || [],
      };
      setProfileForm(initialForm);
      setOriginalProfileForm(initialForm);

      // Check which payment modes lack default accounts for this company
      const modeNames = (profile.payments || [])
        .map((p: any) => p.mode_of_payment)
        .filter((m: any) => m);
      await checkPaymentModeAccounts(modeNames, profile.company);
    } catch {
      setSelectedProfile(null);
    }
  };

  useEffect(() => {
    fetchProfiles();
    fetchOptions();
  }, [activeBranchId]);

  // Key on the serialized mode list rather than the `payments` array
  // reference -- profileForm.payments gets a new array identity on every
  // keystroke in the mode-of-payment picker (each onChange does
  // `[...profileForm.payments]`), so keying on the array itself reran this
  // effect (and its one-get-per-mode account lookup) on every character
  // typed instead of only when the actual set of modes changed.
  const paymentModeNamesKey = (profileForm.payments || [])
    .map((p: any) => p.mode_of_payment)
    .filter((m: any) => m)
    .join('|');

  useEffect(() => {
    if (selectedProfile && profileForm.company && paymentModeNamesKey) {
      const modeNames = paymentModeNamesKey.split('|');
      checkPaymentModeAccounts(modeNames, profileForm.company);
    }
  }, [profileForm.company, paymentModeNamesKey, selectedProfile]);

  // View Mode: Open read-only detail view
  const handleProfileView = (profile: PosProfileRecord) => {
    setIsEditMode(false);
    setActiveDetailTab('details');
    fetchProfileDetails(profile.name);
  };

  // Direct Edit Mode: Open editable detail view
  const handleProfileEdit = (profile: PosProfileRecord) => {
    setIsEditMode(true);
    setActiveDetailTab('details');
    fetchProfileDetails(profile.name);
  };

  const handleSaveProfile = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    if (!selectedProfile) return;

    const hasDefaultPayment = (profileForm.payments || []).some((p: any) => p.mode_of_payment && p.default);
    if (!hasDefaultPayment) {
      showToast.error(__('Please select a default mode of payment'));
      return;
    }

    const getNormalizedProfileData = (form: Record<string, any>) => {
      return {
        company: form.company || '',
        warehouse: form.warehouse || '',
        selling_price_list: form.selling_price_list || '',
        print_format: form.print_format || '',
        custom_enable_discount: form.custom_enable_discount ? 1 : 0,
        custom_enable_kot_reprint: form.custom_enable_kot_reprint ? 1 : 0,
        custom_daily_pos_close: form.custom_daily_pos_close ? 1 : 0,
        validate_outdated_pos_opening: form.validate_outdated_pos_opening ? 1 : 0,
        custom_edit_order_type: form.custom_edit_order_type ? 1 : 0,
        custom_enable_payment_without_printing: form.custom_enable_payment_without_printing ? 1 : 0,
        paid_limit: form.paid_limit || '',
        table_attention_time: form.table_attention_time || '',
        custom_reset_order_number_daily: form.custom_reset_order_number_daily ? 1 : 0,
        custom_visible_counters: (form.custom_visible_counters || []).map((c: any) => c.pos_profile).sort(),
        custom_rooms: (form.custom_rooms || []).map((r: any) => r.room).sort(),
        applicable_for_users: (form.applicable_for_users || [])
          .filter((u: any) => u.user)
          .map((u: any) => ({ user: u.user, default: u.default ? 1 : 0 })),
        custom_captains: (form.custom_captains || [])
          .filter((u: any) => u.user)
          .map((u: any) => ({ user: u.user })),
        payments: (form.payments || [])
          .filter((p: any) => p.mode_of_payment)
          .map((p: any) => ({ mode_of_payment: p.mode_of_payment, default: p.default ? 1 : 0 })),
      };
    };

    const originalNorm = getNormalizedProfileData(originalProfileForm);
    const currentNorm = getNormalizedProfileData(profileForm);

    if (JSON.stringify(originalNorm) === JSON.stringify(currentNorm)) {
      showToast.warning(__('No changes in document'));
      return;
    }

    setSaving(true);
    try {
      let defaultCostCenter = '';
      let writeOffAccount = '';
      if (profileForm.company) {
        try {
          const compDoc = await call<any>('frappe.client.get', {
            doctype: 'Company',
            name: profileForm.company
          });
          const comp = compDoc.message || compDoc;
          const abbr = comp.abbr || '';
          defaultCostCenter = comp.default_cost_center || (abbr ? `Main - ${abbr}` : '');
          writeOffAccount = comp.write_off_account || (abbr ? `Write Off - ${abbr}` : '');
        } catch (e) {
          console.error("Failed to fetch company details", e);
        }

        if (!defaultCostCenter) {
           try {
             const ccList = await call<any>('frappe.client.get_list', { doctype: 'Cost Center', filters: [['company', '=', profileForm.company], ['is_group', '=', 0]], limit_page_length: 1 });
             const records = ccList.message || ccList || [];
             if (records.length > 0) defaultCostCenter = records[0].name;
           } catch(e) {}
        }
        if (!writeOffAccount) {
           try {
             const accList = await call<any>('frappe.client.get_list', { doctype: 'Account', filters: [['company', '=', profileForm.company], ['is_group', '=', 0]], limit_page_length: 1 });
             const records = accList.message || accList || [];
             if (records.length > 0) writeOffAccount = records[0].name;
           } catch(e) {}
        }
      }

      // Same account-mapping guard as create: any payment mode without a
      // company-scoped default account crashes ERPNext's own POS Profile
      // validation on save.
      const editModeNames = (profileForm.payments || [])
        .filter((p: any) => p.mode_of_payment)
        .map((p: any) => p.mode_of_payment);
      if (editModeNames.length > 0 && profileForm.company) {
        await call('ury.ury_pos.api.ensure_payment_mode_accounts', {
          modes: editModeNames,
          company: profileForm.company,
        });
      }

      await call('frappe.client.set_value', {
        doctype: 'POS Profile',
        name: selectedProfile.name,
        fieldname: {
          company: profileForm.company,
          warehouse: profileForm.warehouse,
          branch: profileForm.branch || undefined,
          selling_price_list: profileForm.selling_price_list,
          print_format: profileForm.print_format,
          custom_enable_discount: profileForm.custom_enable_discount,
          custom_enable_kot_reprint: profileForm.custom_enable_kot_reprint,
          custom_daily_pos_close: profileForm.custom_daily_pos_close,
          validate_outdated_pos_opening: profileForm.validate_outdated_pos_opening,
          custom_edit_order_type: profileForm.custom_edit_order_type,
          custom_enable_payment_without_printing: profileForm.custom_enable_payment_without_printing,
          paid_limit: profileForm.paid_limit,
          table_attention_time: profileForm.table_attention_time,
          custom_reset_order_number_daily: profileForm.custom_reset_order_number_daily,
          custom_visible_counters: profileForm.custom_visible_counters,
          custom_rooms: profileForm.custom_rooms,
          custom_captains: (profileForm.custom_captains || []).filter((u: any) => u.user),
          write_off_account: writeOffAccount || `Write Off - ${profileForm.company}`,
          write_off_cost_center: defaultCostCenter || `Main - ${profileForm.company}`,
        },
      });

      if (profileForm.applicable_for_users && profileForm.applicable_for_users.length > 0) {
        await call('frappe.client.set_value', {
          doctype: 'POS Profile',
          name: selectedProfile.name,
          fieldname: {
            applicable_for_users: profileForm.applicable_for_users.filter((u: any) => u.user),
          },
        });
      }
      if (profileForm.payments && profileForm.payments.length > 0) {
        await call('frappe.client.set_value', {
          doctype: 'POS Profile',
          name: selectedProfile.name,
          fieldname: {
            payments: profileForm.payments.filter((p: any) => p.mode_of_payment),
          },
        });
      }

      showToast.success(__('POS Profile saved successfully'));
      fetchProfiles();
      setIsEditMode(false); // Return to read-only View Mode after successful save
    } catch (err: any) {
      showToast.error(parseFrappeError(err) || __('Failed to save POS Profile'));
      // Remains in Edit Mode if save fails
    } finally {
      setSaving(false);
    }
  };

  /** One switch per name; the names switched on are the rows of the `field` table. */
  const switchList = ({ title, note, field, linkField, names }: {
    title: string; note?: string; field: string; linkField: string; names: string[];
  }) => {
    if (names.length === 0) return null;
    const rows: any[] = profileForm[field] || [];
    return (
      <div>
        <h4 className="font-bold text-foreground text-xs uppercase tracking-wider mb-3 pb-2 border-b border-border">{title}</h4>
        {note && <p className="text-xs text-muted-foreground mb-3">{note}</p>}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {names.map((name) => (
            <div key={name} className="flex items-center gap-2 p-3 rounded-lg border border-border bg-muted/50">
              <Switch
                id={`${field}_${name}`}
                disabled={!isEditMode}
                checked={rows.some((row) => row[linkField] === name)}
                onCheckedChange={(checked) => setProfileForm(p => ({
                  ...p,
                  [field]: checked ? [...rows, { [linkField]: name }] : rows.filter((row) => row[linkField] !== name),
                }))}
              />
              <label htmlFor={`${field}_${name}`} className="font-medium text-foreground cursor-pointer text-xs">{name}</label>
            </div>
          ))}
        </div>
      </div>
    );
  };

  // Render POS Profile Detail Page View
  if (selectedProfile) {
    return (
      <div className="space-y-6">
        {/* Navigation & Action Header */}
        <div className="flex flex-col md:flex-row items-start md:items-center justify-between gap-4 pb-4 border-b border-border">
          <div className="flex items-center gap-3">
            <Button
              variant="outline"
              onClick={() => setSelectedProfile(null)}
              className="text-foreground hover:text-primary flex items-center gap-1.5 shadow-2xs"
            >
              <ArrowLeft className="w-4 h-4 rtl:-scale-x-100" />
              <span>{__('Back')}</span>
            </Button>
            <div className="h-5 w-px bg-muted" />
            <div>
              <h2 className="text-lg font-bold text-foreground">{__('POS Profile:')} {selectedProfile.name}</h2>
              <p className="text-xs text-muted-foreground">
                {__('Company:')} {selectedProfile.company || __('Not specified')} &bull; {__('Branch:')} {selectedProfile.branch || __('Main Branch')}
              </p>
            </div>
          </div>
          {isEditMode ? (
            <Button
              type="button"
              onClick={() => handleSaveProfile()}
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

        {/* Detail Tabs */}
        <div className="flex items-center gap-1 p-1 bg-muted rounded-lg w-fit">
          <button
            onClick={() => setActiveDetailTab('details')}
            className={`flex items-center gap-2 px-4 py-2 rounded-lg text-xs font-semibold transition-all ${activeDetailTab === 'details' ? 'bg-card text-primary shadow-xs font-bold' : 'text-muted-foreground hover:bg-muted'
              }`}
          >
            <Settings2 className="w-4 h-4" />
            <span>{__('Details')}</span>
          </button>
          <button
            onClick={() => setActiveDetailTab('print_settings')}
            className={`flex items-center gap-2 px-4 py-2 rounded-lg text-xs font-semibold transition-all ${activeDetailTab === 'print_settings' ? 'bg-card text-primary shadow-xs font-bold' : 'text-muted-foreground hover:bg-muted'
              }`}
          >
            <Printer className="w-4 h-4" />
            <span>{__('Print Settings')}</span>
          </button>
          <button
            onClick={() => setActiveDetailTab('users_payments')}
            className={`flex items-center gap-2 px-4 py-2 rounded-lg text-xs font-semibold transition-all ${activeDetailTab === 'users_payments' ? 'bg-card text-primary shadow-xs font-bold' : 'text-muted-foreground hover:bg-muted'
              }`}
          >
            <Shield className="w-4 h-4" />
            <span>{__('Users & Payments')}</span>
          </button>
        </div>

        {/* Tab Contents */}
        <Card className="p-6 bg-card border border-border rounded-lg shadow-xs">
          <form onSubmit={handleSaveProfile} className="space-y-6 text-sm">
            {/* DETAILS TAB */}
            {activeDetailTab === 'details' && (
              <div className="space-y-6">
                <div>
                  <h4 className="font-bold text-foreground text-xs uppercase tracking-wider mb-3 pb-2 border-b border-border">
                    {__('General Settings')}
                  </h4>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4 mb-4">
                    <div>
                      <label className="block font-semibold text-foreground mb-1.5">{__('Company')}</label>
                      <SearchableSelect
                        id="profile_company"
                        disabled={!isEditMode}
                        value={profileForm.company || ''}
                        onChange={(_, val) => setProfileForm(p => ({ ...p, company: val }))}
                        options={[
                          { value: '', label: __('Select Company') },
                          ...options.companies.map((c: any) => ({ value: c.name, label: c.name }))
                        ]}
                        placeholder={__('Select Company')}
                      />
                    </div>
                    <div>
                      <label className="block font-semibold text-foreground mb-1.5">{__('Warehouse')}</label>
                      <SearchableSelect
                        id="profile_warehouse"
                        disabled={!isEditMode}
                        value={profileForm.warehouse || ''}
                        onChange={(_, val) => setProfileForm(p => ({ ...p, warehouse: val }))}
                        options={[
                          { value: '', label: __('Select Warehouse') },
                          ...options.warehouses.map((w: any) => ({ value: w.name, label: w.name }))
                        ]}
                        placeholder={__('Select Warehouse')}
                      />
                    </div>
                  </div>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    <div>
                      <label className="block font-semibold text-foreground mb-1.5">{__('Price List')}</label>
                      <Input
                        disabled={!isEditMode}
                        value={profileForm.selling_price_list || ''}
                        onChange={(e) => setProfileForm(p => ({ ...p, selling_price_list: e.target.value }))}
                        placeholder={__('Standard Selling')}
                      />
                    </div>
                    <div>
                      <label className="block font-semibold text-foreground mb-1.5">{__('Print Format')}</label>
                      <Input
                        disabled={!isEditMode}
                        value={profileForm.print_format || ''}
                        onChange={(e) => setProfileForm(p => ({ ...p, print_format: e.target.value }))}
                        placeholder={__('Default')}
                      />
                    </div>
                  </div>
                </div>

                <div>
                  <h4 className="font-bold text-foreground text-xs uppercase tracking-wider mb-3 pb-2 border-b border-border">
                    {__('Feature Toggles')}
                  </h4>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    {[
                      { key: 'custom_enable_discount', label: __('Enable Item Discounts') },
                      { key: 'custom_enable_payment_without_printing', label: __('Enable Payment Without Printing') },
                      { key: 'custom_enable_kot_reprint', label: __('Enable KOT Reprint') },
                      { key: 'custom_daily_pos_close', label: __('Require Daily POS Closing') },
                      { key: 'validate_outdated_pos_opening', label: __('Validate Outdated POS Opening Entry') },
                      { key: 'custom_edit_order_type', label: __('Enable Order Type Edit') },
                      { key: 'custom_reset_order_number_daily', label: __('Reset Order Number Daily') },
                    ].map(({ key, label }) => (
                      <div key={key} className="flex items-center gap-2 p-3 rounded-lg border border-border bg-muted/50">
                        <Switch
                          id={key}
                          disabled={!isEditMode}
                          checked={!!profileForm[key]}
                          onCheckedChange={(checked) => setProfileForm(p => ({ ...p, [key]: checked ? 1 : 0 }))}
                        />
                        <label htmlFor={key} className="font-medium text-foreground cursor-pointer text-xs">{label}</label>
                      </div>
                    ))}
                  </div>
                </div>

                <div>
                  <h4 className="font-bold text-foreground text-xs uppercase tracking-wider mb-3 pb-2 border-b border-border">
                    {__('Numeric Settings')}
                  </h4>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    <div>
                      <label className="block font-semibold text-foreground mb-1.5">{__('Show Limited Paid Invoices (Number)')}</label>
                      <Input
                        type="number"
                        disabled={!isEditMode}
                        value={profileForm.paid_limit || ''}
                        onChange={(e) => setProfileForm(p => ({ ...p, paid_limit: e.target.value }))}
                        placeholder={__('e.g. 10')}
                      />
                    </div>
                    <div>
                      <label className="block font-semibold text-foreground mb-1.5">{__('Table Attention Time (minutes)')}</label>
                      <Input
                        type="number"
                        disabled={!isEditMode}
                        value={profileForm.table_attention_time || ''}
                        onChange={(e) => setProfileForm(p => ({ ...p, table_attention_time: e.target.value }))}
                        placeholder={__('e.g. 15')}
                      />
                    </div>
                  </div>
                </div>
              </div>
            )}

            {/* PRINT SETTINGS TAB */}
            {activeDetailTab === 'print_settings' && (
              <div className="space-y-6">
                <div>
                  <h4 className="font-bold text-foreground text-xs uppercase tracking-wider mb-3 pb-2 border-b border-border">
                    {__('Printer & QZ Configuration')}
                  </h4>
                  <div className="space-y-4">
                    <div>
                      <label className="block font-semibold text-foreground mb-1.5">{__('Default Print Format')}</label>
                      <Input
                        disabled={!isEditMode}
                        value={profileForm.print_format || ''}
                        onChange={(e) => setProfileForm(p => ({ ...p, print_format: e.target.value }))}
                        placeholder={__('Default')}
                      />
                    </div>

                    <div className="p-4 rounded-lg bg-muted border border-border text-xs space-y-3">
                      <div className="flex items-center justify-between">
                        <span className="font-bold text-foreground flex items-center gap-1.5">
                          <Printer className="w-4 h-4 text-primary" />
                          {__('QZ Tray Hardware Printing & KOT Routing')}
                        </span>
                        <Badge variant="outline" className="border-primary/20 bg-primary/10 text-primary">
                          {__('Direct Thermal Ready')}
                        </Badge>
                      </div>
                      <p className="text-muted-foreground">
                        {__('Bill printer and KOT kitchen printer configuration are loaded automatically from POS Profile events and URY Printer Mappings.')}
                      </p>
                    </div>
                  </div>
                </div>
              </div>
            )}

            {/* USERS & PAYMENTS TAB */}
            {activeDetailTab === 'users_payments' && (
              <div className="space-y-6">
                {/* Applicable For Users */}
                <div>
                  <h4 className="font-bold text-foreground text-xs uppercase tracking-wider mb-3 pb-2 border-b border-border">
                    {__('Applicable For Users')}
                  </h4>
                  <div className="space-y-2 mb-3">
                    {(profileForm.applicable_for_users || []).map((row: any, idx: number) => (
                      <div key={idx} className="flex gap-2 items-center">
                        <div className="flex-1">
                          <SearchableSelect
                            id={`user_${idx}`}
                            disabled={!isEditMode}
                            value={row.user || ''}
                            onChange={(_, val) => {
                              const newRows = [...(profileForm.applicable_for_users || [])];
                              newRows[idx].user = val;
                              setProfileForm({ ...profileForm, applicable_for_users: newRows });
                            }}
                            options={[
                              { value: '', label: __('Select User') },
                              ...options.users.map((u: any) => ({ value: u.name, label: u.full_name || u.name }))
                            ]}
                            placeholder={__('Select User')}
                          />
                        </div>
                        <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
                          <Switch
                            disabled={!isEditMode}
                            checked={row.default === 1}
                            onCheckedChange={checked => {
                              const newRows = [...(profileForm.applicable_for_users || [])];
                              newRows[idx].default = checked ? 1 : 0;
                              setProfileForm({ ...profileForm, applicable_for_users: newRows });
                            }}
                          />
                          <span>{__('Default')}</span>
                        </div>
                        {isEditMode && (
                          <button type="button" className="text-muted-foreground hover:text-red-500 p-1" onClick={() => {
                            const newRows = (profileForm.applicable_for_users || []).filter((_: any, i: number) => i !== idx);
                            setProfileForm({ ...profileForm, applicable_for_users: newRows });
                          }}>
                            <X className="w-4 h-4" />
                          </button>
                        )}
                      </div>
                    ))}
                  </div>
                  {isEditMode && (
                    <Button
                      type="button"
                      variant="outline"
                      className="text-primary border-primary/20 hover:bg-primary/5 text-xs flex items-center gap-1"
                      onClick={() => setProfileForm({ ...profileForm, applicable_for_users: [...(profileForm.applicable_for_users || []), { user: '', default: 0 }] })}
                    >
                      <Plus className="w-3.5 h-3.5" />
                      <span>{__('Add User')}</span>
                    </Button>
                  )}
                </div>

                {/* Captains */}
                <div>
                  <h4 className="font-bold text-foreground text-xs uppercase tracking-wider mb-3 pb-2 border-b border-border">
                    {__('Captains')}
                  </h4>
                  <div className="space-y-2 mb-3">
                    {(profileForm.custom_captains || []).map((row: any, idx: number) => (
                      <div key={idx} className="flex gap-2 items-center">
                        <div className="flex-1">
                          <SearchableSelect
                            id={`captain_${idx}`}
                            disabled={!isEditMode}
                            value={row.user || ''}
                            onChange={(_, val) => {
                              const newRows = [...(profileForm.custom_captains || [])];
                              newRows[idx].user = val;
                              setProfileForm({ ...profileForm, custom_captains: newRows });
                            }}
                            options={[
                              { value: '', label: __('Select User') },
                              ...options.users.map((u: any) => ({ value: u.name, label: u.full_name || u.name }))
                            ]}
                            placeholder={__('Select User')}
                          />
                        </div>
                        {isEditMode && (
                          <button type="button" className="text-muted-foreground hover:text-red-500 p-1" onClick={() => {
                            const newRows = (profileForm.custom_captains || []).filter((_: any, i: number) => i !== idx);
                            setProfileForm({ ...profileForm, custom_captains: newRows });
                          }}>
                            <X className="w-4 h-4" />
                          </button>
                        )}
                      </div>
                    ))}
                  </div>
                  {isEditMode && (
                    <Button
                      type="button"
                      variant="outline"
                      className="text-primary border-primary/20 hover:bg-primary/5 text-xs flex items-center gap-1"
                      onClick={() => setProfileForm({ ...profileForm, custom_captains: [...(profileForm.custom_captains || []), { user: '' }] })}
                    >
                      <Plus className="w-3.5 h-3.5" />
                      <span>{__('Add Captain')}</span>
                    </Button>
                  )}
                </div>

                {switchList({
                  title: __('Can Also See Bills Of'), field: 'custom_visible_counters', linkField: 'pos_profile', names: otherCounters,
                })}
                {switchList({
                  title: __('Rooms'), field: 'custom_rooms', linkField: 'room', names: branchRooms,
                  note: __('Users of this counter get only the selected rooms. None selected: all rooms.'),
                })}

                {/* Mode of Payment */}
                <div>
                  <h4 className="font-bold text-foreground text-xs uppercase tracking-wider mb-3 pb-2 border-b border-border">
                    {__('Mode of Payment')}
                  </h4>
                  <div className="space-y-2 mb-3">
                    {(profileForm.payments || []).map((row: any, idx: number) => {
                      const modeName = row.mode_of_payment;
                      const isMissingAccount = modeName && modesWithoutAccounts.has(modeName);
                      return (
                        <div key={idx} className={`flex gap-2 items-center ${isMissingAccount ? 'relative' : ''}`}>
                          <div className="flex-1">
                            <SearchableSelect
                              id={`payment_${idx}`}
                              disabled={!isEditMode}
                              value={row.mode_of_payment || ''}
                              onChange={(_, val) => {
                                const newRows = [...(profileForm.payments || [])];
                                newRows[idx].mode_of_payment = val;
                                setProfileForm({ ...profileForm, payments: newRows });
                              }}
                              options={[
                                { value: '', label: __('Select Payment Mode') },
                                ...options.payments.map((p: any) => ({ value: p.name, label: p.name }))
                              ]}
                              placeholder={__('Select Payment Mode')}
                            />
                            {isMissingAccount && (
                              <div className="text-xs text-red-600 dark:text-red-400 mt-1 flex items-center gap-1">
                                <span className="inline-block w-1.5 h-1.5 bg-red-600 dark:bg-red-400 rounded-full"></span>
                                <span>{__('No default account configured for this mode in')} {profileForm.company}</span>
                              </div>
                            )}
                          </div>
                          <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
                            <Switch
                              disabled={!isEditMode}
                              checked={row.default === 1}
                              onCheckedChange={checked => {
                                const newRows = [...(profileForm.payments || [])];
                                newRows[idx].default = checked ? 1 : 0;
                                setProfileForm({ ...profileForm, payments: newRows });
                              }}
                            />
                            <span>{__('Default')}</span>
                          </div>
                          {isEditMode && (
                            <button type="button" className="text-muted-foreground hover:text-red-500 p-1" onClick={() => {
                              const newRows = (profileForm.payments || []).filter((_: any, i: number) => i !== idx);
                              setProfileForm({ ...profileForm, payments: newRows });
                            }}>
                              <X className="w-4 h-4" />
                            </button>
                          )}
                        </div>
                      );
                    })}
                  </div>
                  {isEditMode && (
                    <Button
                      type="button"
                      variant="outline"
                      className="text-primary border-primary/20 hover:bg-primary/5 text-xs flex items-center gap-1"
                      onClick={() => setProfileForm({ ...profileForm, payments: [...(profileForm.payments || []), { mode_of_payment: '', default: 0 }] })}
                    >
                      <Plus className="w-3.5 h-3.5" />
                      <span>{__('Add Payment')}</span>
                    </Button>
                  )}
                </div>
              </div>
            )}
          </form>
        </Card>
      </div>
    );
  }

  // Render Main POS Profile List View
  return (
    <div className="space-y-6">
      {/* Toolbar */}
      <div className="flex flex-col md:flex-row items-center justify-end gap-4 pb-3 border-b border-border -mx-6 px-6 -mt-6 pt-6">
        <Button
          onClick={openAddDrawer}
          className="bg-primary hover:bg-primary/90 text-white font-semibold flex items-center gap-1.5 shadow-xs"
        >
          <Plus className="w-4 h-4" />
          <span>{__('Add Profile')}</span>
        </Button>
      </div>

      {/* Profiles List View */}
      {loading ? (
        <div className="py-16 flex items-center justify-center bg-card rounded-lg border border-border">
          <Spinner className="w-8 h-8 text-primary" />
        </div>
      ) : profiles.length === 0 ? (
        <Card className="p-12 flex flex-col items-center justify-center text-center rounded-lg border border-border shadow-sm bg-card">
          <div className="w-12 h-12 rounded-full bg-primary/10 flex items-center justify-center mb-4">
            <Layers className="w-6 h-6 text-primary" />
          </div>
          <h3 className="text-lg font-semibold text-foreground mb-1">{__('No POS Profiles Configured')}</h3>
          <p className="text-muted-foreground mb-6 max-w-sm">
            {__('Create a POS Profile to manage billing terminals and cashier permissions.')}
          </p>
          <Button
            onClick={openAddDrawer}
            className="bg-primary hover:bg-primary/90 text-white font-semibold flex items-center gap-1.5 shadow-xs"
          >
            <Plus className="w-4 h-4" />
            <span>{__('Add Profile')}</span>
          </Button>
        </Card>
      ) : (
        <>
          {profiles.length > 0 && (
            <>
              {(() => {
                const columns: DataTableColumn<PosProfileRecord>[] = [
                  { key: 'name', header: __('POS Profile'), render: (row) => <span className="font-semibold">{row.name}</span> },
                  { key: 'warehouse', header: __('Warehouse'), render: (row) => row.warehouse || row.company || '-' },
                  { key: 'selling_price_list', header: __('Price List'), render: (row) => row.selling_price_list || 'Standard Selling' },
                  {
                    key: 'disabled',
                    header: __('Activation Status'),
                    render: (row) => (
                      <Badge variant={!row.disabled ? "success" : "outline"} size="sm">
                        {!row.disabled ? __('Active') : __('Inactive')}
                      </Badge>
                    )
                  },
                  {
                    key: 'actions',
                    header: __('Actions'),
                    align: 'right',
                    render: (row) => (
                      <div className="flex items-center justify-end gap-1">
                        <Button
                          variant="ghost"
                          onClick={() => handleProfileView(row)}
                          className="text-muted-foreground hover:text-primary p-1.5 h-8 w-8"
                          title={__('View Profile')}
                        >
                          <Eye className="w-4 h-4" />
                        </Button>
                        <Button
                          variant="ghost"
                          onClick={() => handleProfileEdit(row)}
                          className="text-muted-foreground hover:text-primary p-1.5 h-8 w-8"
                          title={__('Edit Profile')}
                        >
                          <Edit2 className="w-4 h-4" />
                        </Button>
                      </div>
                    )
                  },
                ];
                return <DataTable columns={columns} rows={profiles} />;
              })()}
            </>
          )}
        </>
      )}

      {/* Add POS Profile Drawer */}
      <SideDrawer
        isOpen={isAddDrawerOpen}
        onClose={() => setIsAddDrawerOpen(false)}
        title={__('Add POS Profile')}
      >
        <form onSubmit={handleAddProfile} className="space-y-6 text-sm">
          <div>
            <label className="block font-semibold text-foreground mb-1.5">{__('Profile Name')} <span className="text-red-500">*</span></label>
            <Input required value={addForm.name} onChange={e => setAddForm({ ...addForm, name: e.target.value })} />
          </div>
          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="block font-semibold text-foreground mb-1.5">{__('Company')} <span className="text-red-500">*</span></label>
              <SearchableSelect
                id="add_profile_company"
                value={addForm.company}
                onChange={(_, val) => setAddForm({ ...addForm, company: val })}
                options={[
                  { value: '', label: __('Select Company') },
                  ...options.companies.map((c: any) => ({ value: c.name, label: c.name }))
                ]}
                placeholder={__('Select Company')}
              />
            </div>
            <div>
              <label className="block font-semibold text-foreground mb-1.5">{__('Branch')}</label>
              {activeBranchId === 'all' ? (
                <SearchableSelect
                  id="add_profile_branch"
                  value={addForm.branch}
                  onChange={(_, val) => setAddForm({ ...addForm, branch: val })}
                  options={[
                    { value: '', label: __('Select Branch') },
                    ...branches.map((b: any) => ({ value: b.name, label: b.name }))
                  ]}
                  placeholder={__('Select Branch')}
                />
              ) : (
                <Input value={addForm.branch} disabled />
              )}
            </div>
          </div>
          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="block font-semibold text-foreground mb-1.5">{__('Warehouse')}</label>
              <SearchableSelect
                id="add_profile_warehouse"
                value={addForm.warehouse}
                onChange={(_, val) => setAddForm({ ...addForm, warehouse: val })}
                options={[
                  { value: '', label: __('Select Warehouse') },
                  ...options.warehouses.map((w: any) => ({ value: w.name, label: w.name }))
                ]}
                placeholder={__('Select Warehouse')}
              />
            </div>
            <div>
              <label className="block font-semibold text-foreground mb-1.5">{__('KOT Naming Series')}</label>
              <Input value={addForm.custom_kot_naming_series} onChange={e => setAddForm({ ...addForm, custom_kot_naming_series: e.target.value })} placeholder={__('e.g. KOT-.YYYY.-')} />
            </div>
          </div>
          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="block font-semibold text-foreground mb-1.5">{__('Price List')}</label>
              <Input value={addForm.selling_price_list} onChange={e => setAddForm({ ...addForm, selling_price_list: e.target.value })} placeholder={__('Standard Selling')} />
            </div>
            <div>
              <label className="block font-semibold text-foreground mb-1.5">{__('Print Format')}</label>
              <Input value={addForm.print_format} onChange={e => setAddForm({ ...addForm, print_format: e.target.value })} placeholder={__('Default')} />
            </div>
          </div>

          <div>
            <div className="flex items-center justify-between mb-2">
              <label className="font-semibold text-foreground">{__('Applicable For Users')}</label>
            </div>
            <div className="space-y-2 mb-3">
              {addForm.applicable_for_users.map((row, idx) => (
                <div key={idx} className="flex gap-2 items-center">
                  <div className="flex-1">
                    <SearchableSelect
                      id={`add_user_${idx}`}
                      value={row.user}
                      onChange={(_, val) => {
                        const newRows = [...addForm.applicable_for_users];
                        newRows[idx].user = val;
                        setAddForm({ ...addForm, applicable_for_users: newRows });
                      }}
                      options={[
                        { value: '', label: __('Select User') },
                        ...options.users.map((u: any) => ({ value: u.name, label: u.full_name || u.name }))
                      ]}
                      placeholder={__('Select User')}
                    />
                  </div>
                  <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
                    <Switch
                      checked={row.default === 1}
                      onCheckedChange={checked => {
                        const newRows = [...addForm.applicable_for_users];
                        newRows[idx].default = checked ? 1 : 0;
                        setAddForm({ ...addForm, applicable_for_users: newRows });
                      }}
                    />
                    <span>{__('Default')}</span>
                  </div>
                  <button type="button" className="text-muted-foreground hover:text-red-500 p-1" onClick={() => {
                    const newRows = addForm.applicable_for_users.filter((_, i) => i !== idx);
                    setAddForm({ ...addForm, applicable_for_users: newRows });
                  }}><X className="w-4 h-4" /></button>
                </div>
              ))}
            </div>
            <Button
              type="button"
              variant="outline"
              className="text-primary border-primary/20 hover:bg-primary/5 text-xs flex items-center gap-1"
              onClick={() => setAddForm({ ...addForm, applicable_for_users: [...addForm.applicable_for_users, { user: '', default: 0 }] })}
            >
              <Plus className="w-3.5 h-3.5" />
              <span>{__('Add User')}</span>
            </Button>
          </div>

          <div>
            <div className="flex items-center justify-between mb-2">
              <label className="font-semibold text-foreground">{__('Mode of Payment')}</label>
            </div>
            <div className="space-y-2 mb-3">
              {addForm.payments.map((row, idx) => (
                <div key={idx} className="flex gap-2 items-center">
                  <div className="flex-1">
                    <SearchableSelect
                      id={`add_payment_${idx}`}
                      value={row.mode_of_payment}
                      onChange={(_, val) => {
                        const newRows = [...addForm.payments];
                        newRows[idx].mode_of_payment = val;
                        setAddForm({ ...addForm, payments: newRows });
                      }}
                      options={[
                        { value: '', label: __('Select Payment Mode') },
                        ...options.payments.map((p: any) => ({ value: p.name, label: p.name }))
                      ]}
                      placeholder={__('Select Payment Mode')}
                    />
                  </div>
                  <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
                    <Switch
                      checked={row.default === 1}
                      onCheckedChange={checked => {
                        const newRows = [...addForm.payments];
                        newRows[idx].default = checked ? 1 : 0;
                        setAddForm({ ...addForm, payments: newRows });
                      }}
                    />
                    <span>{__('Default')}</span>
                  </div>
                  <button type="button" className="text-muted-foreground hover:text-red-500 p-1" onClick={() => {
                    const newRows = addForm.payments.filter((_, i) => i !== idx);
                    setAddForm({ ...addForm, payments: newRows });
                  }}><X className="w-4 h-4" /></button>
                </div>
              ))}
            </div>
            <Button
              type="button"
              variant="outline"
              className="text-primary border-primary/20 hover:bg-primary/5 text-xs flex items-center gap-1"
              onClick={() => setAddForm({ ...addForm, payments: [...addForm.payments, { mode_of_payment: '', default: 0 }] })}
            >
              <Plus className="w-3.5 h-3.5" />
              <span>{__('Add Payment')}</span>
            </Button>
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

export default PosProfilePage;
