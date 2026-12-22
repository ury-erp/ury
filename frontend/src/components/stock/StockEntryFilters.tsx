import React from 'react';
import { DatePicker, Select } from '@ury/ui';
import { EntryDepartment } from '../../services/departmentStockEntry';
import { __ } from '../../i18n';

interface StockEntryFiltersProps {
  departments: EntryDepartment[];
  department: string;
  onDepartmentChange: (department: string) => void;
  fromDate: string;
  onFromDateChange: (date: string) => void;
  toDate: string;
  onToDateChange: (date: string) => void;
}

const labelClass = 'flex flex-col text-xs font-medium text-muted-foreground';

export const StockEntryFilters: React.FC<StockEntryFiltersProps> = ({
  departments,
  department,
  onDepartmentChange,
  fromDate,
  onFromDateChange,
  toDate,
  onToDateChange,
}) => (
  <div className="mt-4 flex flex-col gap-3 sm:flex-row sm:items-center">
    <label className={labelClass}>
      {__('Department')}
      <Select
        aria-label={__('Department')}
        value={department}
        onChange={(event) => onDepartmentChange(event.target.value)}
        className="mt-1"
      >
        <option value="">{__('All departments')}</option>
        {departments.map((row) => (
          <option key={row.name} value={row.name}>
            {row.department_name}
          </option>
        ))}
      </Select>
    </label>
    <label className={labelClass}>
      {__('From')}
      <DatePicker
        id="from-date"
        aria-label={__('From date')}
        value={fromDate}
        onChange={(_id, next) => onFromDateChange(next)}
        className="mt-1 w-[150px]"
      />
    </label>
    <label className={labelClass}>
      {__('To')}
      <DatePicker
        id="to-date"
        aria-label={__('To date')}
        value={toDate}
        onChange={(_id, next) => onToDateChange(next)}
        className="mt-1 w-[150px]"
      />
    </label>
  </div>
);
