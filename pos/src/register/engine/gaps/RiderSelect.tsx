import { useEffect, useState } from 'react';
import { parseFrappeError } from '@ury/core';
import { Select, SelectItem, showToast } from '@ury/ui';
import { t } from '../../../i18n';
import { getDeliveryRiders, setDeliveryRider, type DeliveryRider } from '../../../lib/register-api';
import { usePOSStore } from '../../../store/pos-store';

// The select cannot hold an empty value.
const NONE = '__none__';

function Riders({ invoice, rider }: { invoice: string; rider: string | null }) {
  const [riders, setRiders] = useState<DeliveryRider[]>([]);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    getDeliveryRiders()
      .then(list => setRiders(list || []))
      .catch(error => console.error('Failed to fetch riders:', error));
  }, []);

  if (riders.length === 0) return null;

  const assign = async (value: string) => {
    const next = value === NONE ? null : value;
    setBusy(true);
    try {
      await setDeliveryRider(invoice, next);
      usePOSStore.setState(state => (state.savedInvoice?.name === invoice
        ? { savedInvoice: { ...state.savedInvoice, rider: next } }
        : {}));
    } catch (error) {
      console.error('Failed to set rider:', error);
      showToast.error(parseFrappeError(error, t('register_extras.rider_failed')));
    }
    setBusy(false);
  };

  return (
    <div data-part="rider" className="flex items-center gap-2">
      <span className="shrink-0 text-sm font-medium text-gray-700">{t('register_extras.rider')}</span>
      <Select
        className="h-11 min-w-0 flex-1 [&>select]:h-11"
        aria-label={t('register_extras.rider')}
        placeholder={t('register_extras.rider')}
        value={rider || NONE}
        disabled={busy}
        onValueChange={assign}
      >
        <SelectItem value={NONE}>{t('register_extras.no_rider')}</SelectItem>
        {riders.map(entry => (
          <SelectItem key={entry.name} value={entry.name}>{entry.full_name || entry.name}</SelectItem>
        ))}
      </Select>
    </div>
  );
}

/** Delivery rider of a saved, unpaid Delivery bill. */
export function RiderSelect() {
  const saved = usePOSStore(s => s.savedInvoice);
  if (!saved || saved.orderType !== 'Delivery' || saved.docstatus !== 0) return null;
  return <Riders key={saved.name} invoice={saved.name} rider={saved.rider ?? null} />;
}
