import { useState } from 'react';
import { usePOSStore } from '../store/pos-store';
import { useRootStore } from '../store/root-store';
import { cn } from '@ury/ui';
import { Button } from '@ury/ui';
import TableSelectionDialog from './TableSelectionDialog';
import { DEFAULT_ORDER_TYPE, DINE_IN, ORDER_TYPES, orderTypeLabel, type OrderType} from '../data/order-types';
import { HandPlatter } from 'lucide-react';
import { isUserRestrictedFromTableOrders } from '@ury/core';
import { formatMergedTableLabel } from '../lib/table-utils';
import { t } from '../i18n';

interface OrderTypeSelectProps {
  disabled?: boolean;
}

const OrderTypeSelect = ({ disabled }: OrderTypeSelectProps) => {
  const {
    selectedOrderType,
    setSelectedOrderType,
    changeOrderTypeOnUpdate,
    selectedTable,
    tableOrder,
    posProfile,
    isUpdatingOrder,
  } = usePOSStore();
  const { user } = useRootStore();
  const [showTableDialog, setShowTableDialog] = useState(false);

  // Check if user is restricted from table orders
  const isRestrictedFromTableOrders = isUserRestrictedFromTableOrders(user, posProfile);

  const handleOrderTypeSelect = (type: OrderType) => {
    // Prevent selecting "Dine In" if user is restricted
    if (type === DINE_IN && isRestrictedFromTableOrders) {
      return;
    }
    
    if (isUpdatingOrder) {
      changeOrderTypeOnUpdate(type);
      if (type === DINE_IN) {
        setShowTableDialog(true);
      }
      return;
    }

    setSelectedOrderType(type);
    if (type === DINE_IN) {
      setShowTableDialog(true);
    }
  };

  // Editing an existing invoice locks the type unless the profile enables
  // "Enable Order Type Edit". The server re-prices the order for the new type
  // and releases / assigns the table when moving off / onto Dine In.
  const canEditExistingOrderType = !!posProfile?.edit_order_type;

  const handleTableDialogClose = () => {
    setShowTableDialog(false);
    // Use a timeout to allow state to update before checking
    setTimeout(() => {
      const currentState = usePOSStore.getState();
      if (currentState.selectedOrderType === DINE_IN && !currentState.selectedTable) {
        if (currentState.isUpdatingOrder && currentState.originalOrderType) {
          // No table picked: keep the invoice's original type, stay in edit mode.
          currentState.changeOrderTypeOnUpdate(currentState.originalOrderType);
        } else {
          setSelectedOrderType(DEFAULT_ORDER_TYPE);
        }
      }
    }, 100);
  };

  const tableDisplayLabel =
    selectedTable && tableOrder?.message?.restaurant_table
      ? formatMergedTableLabel(
          tableOrder.message.restaurant_table,
          tableOrder.message.custom_merged_tables
        )
      : selectedTable;

  return (
    <div>
      <div className="flex gap-2 overflow-x-auto pb-2 -mx-2 px-2">
        {ORDER_TYPES.map(({ value, icon: Icon }) => {
          const isDineIn = value === DINE_IN;
          const lockedWhileUpdating = isUpdatingOrder && !canEditExistingOrderType;
          const isDisabled = disabled || (isDineIn && isRestrictedFromTableOrders) || lockedWhileUpdating;
          
          return (
            <Button
              key={value}
              onClick={() => handleOrderTypeSelect(value)}
              variant={selectedOrderType === value ? 'default' : 'outline'}
              className={cn(
                'h-fit flex items-center gap-2 px-3 py-1.5 rounded-lg text-sm font-medium whitespace-nowrap bg-white border transition-colors',
                selectedOrderType === value
                ? 'text-primary-700 bg-primary-50 border-primary-600 hover:bg-primary-50'
                : 'text-gray-700 border-border hover:bg-gray-50',
                isDisabled && 'opacity-50 cursor-not-allowed'
              )}
              disabled={isDisabled}
              title={isDineIn && isRestrictedFromTableOrders ? t('errors.dine_in_restricted') || 'Dine In is not available for your role' : undefined}
            >
              <Icon className="w-4 h-4" />
              {orderTypeLabel(value)}
            </Button>
          );
        })}
      </div>

      {selectedOrderType === DINE_IN && selectedTable && (
        <Button
          onClick={() => setShowTableDialog(true)}
          variant="ghost"
          className="h-fit w-fit gap-x-2 mt-2 text-sm text-primary-600 hover:text-primary-700"
          disabled={disabled}
        >
          <HandPlatter className="w-4 h-4" /> {tableDisplayLabel}
        </Button>
      )}

      {showTableDialog && (
        <TableSelectionDialog onClose={handleTableDialogClose} />
      )}
    </div>
  );
};

export default OrderTypeSelect; 