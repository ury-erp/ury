import { useCallback, useEffect, useState } from 'react';
import { Bell } from 'lucide-react';
import { Button, showToast } from '@ury/ui';
import type { POSInvoice } from '../lib/invoice-api';
import {
  acknowledgeServiceRequest,
  listOpenServiceRequests,
  resolveServiceRequest,
  type ServiceRequest,
} from '../lib/service-request-api';
import { formatElapsed, parseFrappeDatetime } from '../lib/invoice-print-warning';
import { t } from '../i18n';

const POLL_INTERVAL_MS = 30_000;

interface BillRequestStripProps {
  branch: string;
  findBills: (table: string) => Promise<POSInvoice[]>;
  onOpenBill: (bill: POSInvoice) => void | Promise<void>;
}

/** Tables that asked for their bill, oldest first. Takes no space while there are none. */
export default function BillRequestStrip({ branch, findBills, onOpenBill }: BillRequestStripProps) {
  const [requests, setRequests] = useState<ServiceRequest[]>([]);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  // Several open bills on one table: the cashier picks, never the till.
  const [choices, setChoices] = useState<{ table: string; bills: POSInvoice[] } | null>(null);

  const load = useCallback(async () => {
    try {
      const rows = await listOpenServiceRequests(branch);
      setRequests(rows.filter((row) => row.request_type === 'Bill'));
      setFailed(false);
    } catch (error) {
      console.error('Failed to load bill requests:', error);
      setFailed(true);
    }
  }, [branch]);

  useEffect(() => {
    load();
    const timer = window.setInterval(load, POLL_INTERVAL_MS);
    return () => window.clearInterval(timer);
  }, [load]);

  const run = async (name: string, errorKey: string, action: () => Promise<void>) => {
    setBusy(name);
    try {
      await action();
    } catch (error) {
      console.error('Bill request action failed:', error);
      showToast.error(t(errorKey));
    } finally {
      setBusy(null);
    }
  };

  const openBill = (request: ServiceRequest) =>
    run(request.name, 'bill_requests.lookup_failed', async () => {
      setChoices(null);
      const bills = await findBills(request.table);
      if (bills.length === 1) await onOpenBill(bills[0]);
      else if (bills.length) setChoices({ table: request.table, bills });
      else showToast.error(t('bill_requests.no_open_bill', { table: request.table }));
    });

  const acknowledge = (name: string) =>
    run(name, 'captain.ack_failed', async () => {
      await acknowledgeServiceRequest(name);
      await load();
    });

  const resolve = (name: string) =>
    run(name, 'captain.resolve_failed', async () => {
      await resolveServiceRequest(name);
      await load();
    });

  if (!requests.length && !failed) return null;

  return (
    <section
      aria-label={t('bill_requests.title')}
      className="mb-4 rounded-lg border border-amber-300 bg-amber-50 p-3"
    >
      <h2 className="mb-2 flex items-center gap-2 text-sm font-semibold text-gray-900">
        <Bell className="h-4 w-4" />
        {t('bill_requests.title')}
      </h2>
      {failed && <p role="status" className="text-sm text-gray-600">{t('bill_requests.unavailable')}</p>}
      <ul className="flex max-h-40 flex-wrap gap-2 overflow-y-auto">
        {requests.map((request) => {
          const since = parseFrappeDatetime(request.requested_at);
          return (
            <li key={request.name} className="flex items-center gap-2 rounded-md border border-border bg-white p-2">
              <span className="text-sm font-medium text-gray-900">
                {t('pos_ui.table')} {request.table}
              </span>
              {!Number.isNaN(since) && (
                <span className="text-xs tabular-nums text-gray-500">{formatElapsed(Date.now() - since)}</span>
              )}
              <Button className="min-h-11" disabled={busy === request.name} onClick={() => openBill(request)}>
                {t('bill_requests.open_bill')}
              </Button>
              {request.status === 'Open' ? (
                <Button
                  variant="outline"
                  className="min-h-11"
                  disabled={busy === request.name}
                  onClick={() => acknowledge(request.name)}
                >
                  {t('bill_requests.acknowledge')}
                </Button>
              ) : (
                <Button
                  variant="outline"
                  className="min-h-11"
                  disabled={busy === request.name}
                  onClick={() => resolve(request.name)}
                >
                  {t('bill_requests.resolve')}
                </Button>
              )}
            </li>
          );
        })}
      </ul>
      {choices && (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <p className="w-full text-sm text-gray-700">
            {t('bill_requests.choose_bill', { table: choices.table })}
          </p>
          {choices.bills.map((bill) => (
            <Button
              key={bill.name}
              variant="outline"
              className="min-h-11"
              onClick={() => {
                setChoices(null);
                onOpenBill(bill);
              }}
            >
              {bill.name}
            </Button>
          ))}
        </div>
      )}
    </section>
  );
}
