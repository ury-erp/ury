import React, { useState, useEffect } from 'react';
import { useBranchContext } from '../../context/BranchContext';
import { Plus } from 'lucide-react';
import { Button, Checkbox, DataTable, Input, Page, Spinner, showToast, type DataTableColumn, messageToPlainText } from '@ury/ui';
import { SearchableSelect } from '../../components/common/SearchableSelect';
import { dashboardService } from '../../services/dashboard';
import { call } from '@ury/core';
import SideDrawer from '../../components/layout/SideDrawer';
import { ProductionBlocksEditor } from '../../components/production/ProductionBlocksEditor';
import { __ } from '../../i18n';

interface ProductionDepartmentRecord {
  name: string;
  department_name?: string;
  company?: string;
  branch?: string;
  department_manager?: string;
  department_warehouse?: string;
  cost_center?: string;
  enabled?: boolean;
}

export const ProductionDepartmentPage: React.FC = () => {
  const { activeBranchId } = useBranchContext();
  const [departments, setDepartments] = useState<ProductionDepartmentRecord[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [isDrawerOpen, setIsDrawerOpen] = useState<boolean>(false);
  const [editingDepartment, setEditingDepartment] = useState<ProductionDepartmentRecord | null>(null);
  const [saving, setSaving] = useState<boolean>(false);

  const [companies, setCompanies] = useState<{ name: string }[]>([]);
  const [branches, setBranches] = useState<{ name: string }[]>([]);
  const [managers, setManagers] = useState<{ name: string; full_name?: string }[]>([]);
  const [warehouses, setWarehouses] = useState<{ name: string }[]>([]);
  const [costCenters, setCostCenters] = useState<{ name: string }[]>([]);

  const [newDepartment, setNewDepartment] = useState({
    department_name: '',
    company: '',
    branch: '',
    department_manager: '',
    department_warehouse: '',
    cost_center: '',
    enabled: true
  });

  const fetchLookupData = async () => {
    try {
      const [companiesRes, branchesRes, managersRes, warehousesRes, costCentersRes] = await Promise.all([
        dashboardService.getModuleRecords<{ name: string }>('Company', 'all'),
        dashboardService.getModuleRecords<{ name: string }>('Branch', 'all'),
        dashboardService.getModuleRecords<{ name: string; full_name?: string }>('User', 'all'),
        dashboardService.getModuleRecords<{ name: string }>('Warehouse', 'all'),
        dashboardService.getModuleRecords<{ name: string }>('Cost Center', 'all')
      ]);
      setCompanies(companiesRes || []);
      setBranches(branchesRes || []);
      setManagers(managersRes || []);
      setWarehouses(warehousesRes || []);
      setCostCenters(costCentersRes || []);
    } catch (err) {
      console.error('Failed to fetch lookup data', err);
    }
  };

  const fetchDepartments = async () => {
    setLoading(true);
    try {
      const records = await dashboardService.getModuleRecords<ProductionDepartmentRecord>('URY Production Department', activeBranchId);
      setDepartments(records || []);
    } catch {
      setDepartments([]);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchLookupData();
    fetchDepartments();
  }, [activeBranchId]);

  const openAddDrawer = () => {
    setEditingDepartment(null);
    setNewDepartment({
      department_name: '',
      company: '',
      branch: activeBranchId !== 'all' ? activeBranchId : (branches[0]?.name || ''),
      department_manager: '',
      department_warehouse: '',
      cost_center: '',
      enabled: true
    });
    setIsDrawerOpen(true);
  };

  const openEditDrawer = async (department: ProductionDepartmentRecord) => {
    setEditingDepartment(department);
    try {
      const doc = await call<any>('frappe.client.get', {
        doctype: 'URY Production Department',
        name: department.name
      });
      const data = doc.message || doc;
      
      setNewDepartment({
        department_name: data.department_name || data.name,
        company: data.company || '',
        branch: data.branch || '',
        department_manager: data.department_manager || '',
        department_warehouse: data.department_warehouse || '',
        cost_center: data.cost_center || '',
        enabled: data.enabled !== false
      });
    } catch (err) {
      setNewDepartment({
        department_name: department.department_name || department.name,
        company: department.company || '',
        branch: department.branch || '',
        department_manager: department.department_manager || '',
        department_warehouse: department.department_warehouse || '',
        cost_center: department.cost_center || '',
        enabled: department.enabled !== false
      });
    }
    
    setIsDrawerOpen(true);
  };

  const handleSaveDepartment = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newDepartment.department_name || !newDepartment.company || !newDepartment.branch || !newDepartment.department_warehouse || !newDepartment.cost_center) {
      showToast.error(__('Please fill in all required fields'));
      return;
    }
    setSaving(true);
    try {
      const payload = {
        department_name: newDepartment.department_name,
        company: newDepartment.company,
        branch: newDepartment.branch,
        department_manager: newDepartment.department_manager,
        department_warehouse: newDepartment.department_warehouse,
        cost_center: newDepartment.cost_center,
        enabled: newDepartment.enabled
      };

      if (editingDepartment) {
        await call('frappe.client.set_value', {
          doctype: 'URY Production Department',
          name: editingDepartment.name,
          fieldname: payload,
        });
      } else {
        await call('frappe.client.insert', {
          doc: {
            doctype: 'URY Production Department',
            ...payload
          },
        });
      }
      fetchDepartments();
      setIsDrawerOpen(false);
      showToast.success(__('Production Department {0} successfully', [editingDepartment ? 'updated' : 'added']));
    } catch (err: any) {
      console.error('Failed to save Production Department', err);
      let errorMessage = __('Failed to save Production Department');
      if (err._server_messages) {
        try {
          const messages = JSON.parse(err._server_messages);
          if (messages.length > 0) {
            const lastMessage = JSON.parse(messages[messages.length - 1]);
            if (lastMessage.message) {
              errorMessage = messageToPlainText(lastMessage.message);
            }
          }
        } catch (e) {}
      } else if (err.message) {
        errorMessage = err.message;
      }
      showToast.error(errorMessage);
    } finally {
      setSaving(false);
    }
  };

  return (
    <Page>
      {/* Toolbar — Partition Style, no title */}
      <div className="-mx-6 px-6 -mt-6 pt-6 pb-3 border-b border-border flex flex-col md:flex-row items-center justify-end gap-4">
        <Button
          onClick={openAddDrawer}
          className="bg-primary hover:bg-primary/90 text-white font-semibold flex items-center gap-1.5 shadow-xs"
        >
          <Plus className="w-4 h-4" />
          <span>{__('Add Production Department')}</span>
        </Button>
      </div>

      {loading ? (
        <div className="mt-section py-16 flex items-center justify-center bg-card rounded-[9px] border border-hair">
          <Spinner className="w-8 h-8 text-primary" />
        </div>
      ) : departments.length === 0 ? (
        <div className="mt-section px-4 py-[18px] text-xs text-text-tertiary flex items-center gap-2.5 bg-card border border-hair rounded-[9px]">
          <span>{__('Add production departments to organize kitchen operations and control policies.')}</span>
          <Button
            onClick={openAddDrawer}
            variant="chrome"
            size="compactSm"
            className="ms-auto"
          >
            <Plus className="w-3.5 h-3.5" />
            <span>{__('Add Dept')}</span>
          </Button>
        </div>
      ) : (
        <div className="mt-section">
          {(() => {
            const departmentColumns: DataTableColumn<ProductionDepartmentRecord>[] = [
              {
                key: 'department_name',
                header: __('Department'),
                render: (row) => <span className="font-semibold text-foreground">{row.department_name || row.name}</span>,
              },
              {
                key: 'company',
                header: __('Company'),
                render: (row) => <span>{row.company || '-'}</span>,
              },
              {
                key: 'branch',
                header: __('Branch'),
                render: (row) => <span>{row.branch || '-'}</span>,
              },
              {
                key: 'department_warehouse',
                header: __('Warehouse'),
                render: (row) => <span>{row.department_warehouse || '-'}</span>,
              },
            ];
            return (
              <DataTable
                columns={departmentColumns}
                rows={departments}
                emptyMessage={__('No production departments found.')}
                onRowClick={(row) => openEditDrawer(row)}
              />
            );
          })()}
        </div>
      )}

      {/* Add/Edit SideDrawer */}
      <SideDrawer
        isOpen={isDrawerOpen}
        onClose={() => setIsDrawerOpen(false)}
        title={editingDepartment ? __('Edit Production Department') : __('Add Production Department')}
      >
        <form onSubmit={handleSaveDepartment} className="space-y-4 text-sm">
          <div>
            <label className="block font-semibold text-muted-foreground mb-1">{__('Department Name *')}</label>
            <Input
              value={newDepartment.department_name}
              onChange={(e) => setNewDepartment({ ...newDepartment, department_name: e.target.value })}
              required
            />
          </div>

          <div>
            <label className="block font-semibold text-muted-foreground mb-1">{__('Company *')}</label>
            <SearchableSelect
              id="company"
              value={newDepartment.company}
              onChange={(id, val) => setNewDepartment({ ...newDepartment, company: val })}
              options={companies.map(c => ({ value: c.name, label: c.name }))}
              placeholder={__('Select Company')}
            />
          </div>

          <div>
            <label className="block font-semibold text-muted-foreground mb-1">{__('Branch *')}</label>
            <SearchableSelect
              id="branch"
              value={newDepartment.branch}
              onChange={(id, val) => setNewDepartment({ ...newDepartment, branch: val })}
              options={branches.map(b => ({ value: b.name, label: b.name }))}
              placeholder={__('Select Branch')}
            />
          </div>

          <div>
            <label className="block font-semibold text-muted-foreground mb-1">{__('Department Manager')}</label>
            <SearchableSelect
              id="department_manager"
              value={newDepartment.department_manager}
              onChange={(id, val) => setNewDepartment({ ...newDepartment, department_manager: val })}
              options={managers.map(m => ({ value: m.name, label: m.full_name || m.name }))}
              placeholder={__('Select Manager (optional)')}
            />
          </div>

          <div>
            <label className="block font-semibold text-muted-foreground mb-1">{__('Department Warehouse *')}</label>
            <SearchableSelect
              id="department_warehouse"
              value={newDepartment.department_warehouse}
              onChange={(id, val) => setNewDepartment({ ...newDepartment, department_warehouse: val })}
              options={warehouses.map(w => ({ value: w.name, label: w.name }))}
              placeholder={__('Select Warehouse')}
            />
          </div>

          <div>
            <label className="block font-semibold text-muted-foreground mb-1">{__('Cost Center *')}</label>
            <SearchableSelect
              id="cost_center"
              value={newDepartment.cost_center}
              onChange={(id, val) => setNewDepartment({ ...newDepartment, cost_center: val })}
              options={costCenters.map(cc => ({ value: cc.name, label: cc.name }))}
              placeholder={__('Select Cost Center')}
            />
          </div>

          <div className="flex items-center gap-2">
            <Checkbox
              id="enabled"
              size="sm"
              checked={newDepartment.enabled}
              onChange={(e) => setNewDepartment({ ...newDepartment, enabled: e.target.checked })}
            />
            <label htmlFor="enabled" className="font-semibold text-muted-foreground">{__('Enabled')}</label>
          </div>

          <div className="pt-6 flex justify-end gap-2 border-t mt-4 border-border">
            <Button type="button" variant="outline" onClick={() => setIsDrawerOpen(false)} disabled={saving}>
              {__('Cancel')}
            </Button>
            <Button type="submit" className="bg-primary hover:bg-primary/90 text-white disabled:opacity-50 disabled:cursor-not-allowed" disabled={saving}>
              <div className="flex items-center gap-2">
                {saving && <Spinner className="w-4 h-4" />}
                <span>{saving ? __('Saving...') : (editingDepartment ? 'Save Changes' : 'Save Department')}</span>
              </div>
            </Button>
          </div>
        </form>

        {/* Outside the department form: the block add row must not submit it. */}
        {editingDepartment && (
          <div className="mt-6 pt-6 border-t border-border">
            <ProductionBlocksEditor key={editingDepartment.name} department={editingDepartment.name} />
          </div>
        )}
      </SideDrawer>
    </Page>
  );
};

export default ProductionDepartmentPage;
