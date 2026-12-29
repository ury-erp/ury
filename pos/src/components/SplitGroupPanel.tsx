import { useEffect, useMemo, useState } from 'react';
import { ChevronDown, ChevronLeft, ChevronRight, ChevronUp, Link2 } from 'lucide-react';
import { cn } from '@ury/ui';
import { formatCurrency } from '@ury/core';
import { getSplitGroup, type SplitGroupInvoice } from '../lib/invoice-api';
import { t } from '../i18n';
import { Spinner } from '@ury/ui';
import { Button } from '@ury/ui';

interface SplitGroupPanelProps {
  invoiceName: string;
  onOpenInvoice: (invoice: SplitGroupInvoice) => void;
  /** One row, with the sibling bills behind a tap. */
  compact?: boolean;
}

const SplitGroupPanel = ({ invoiceName, onOpenInvoice, compact }: SplitGroupPanelProps) => {
  const [invoices, setInvoices] = useState<SplitGroupInvoice[]>([]);
  const [loading, setLoading] = useState(true);
  const [expanded, setExpanded] = useState(false);

  useEffect(() => {
    let cancelled = false;

    const load = async () => {
      setLoading(true);
      try {
        const result = await getSplitGroup(invoiceName);
        if (!cancelled) {
          setInvoices(result.invoices.length >= 2 ? result.invoices : []);
        }
      } catch {
        if (!cancelled) setInvoices([]);
      } finally {
        if (!cancelled) setLoading(false);
      }
    };

    load();
    return () => {
      cancelled = true;
    };
  }, [invoiceName]);

  const currentIndex = useMemo(
    () => invoices.findIndex((inv) => inv.name === invoiceName),
    [invoices, invoiceName]
  );

  const originalInvoice = useMemo(
    () => invoices.find((inv) => inv.is_original),
    [invoices]
  );

  const openSiblingAtOffset = (offset: number) => {
    if (currentIndex < 0) return;
    const nextIndex = currentIndex + offset;
    if (nextIndex < 0 || nextIndex >= invoices.length) return;
    onOpenInvoice(invoices[nextIndex]);
  };

  const siblingList = (
    <div className="space-y-2">
      {invoices.map((invoice) => {
        const isCurrent = invoice.name === invoiceName;
        const isPaid = invoice.docstatus === 1;

        return (
          <div
            key={invoice.name}
            role="button"
            tabIndex={isCurrent ? -1 : 0}
            onClick={() => {
              if (!isCurrent) onOpenInvoice(invoice);
            }}
            onKeyDown={(e) => {
              if (isCurrent) return;
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                onOpenInvoice(invoice);
              }
            }}
            className={cn(
              'flex items-center justify-between rounded-md border px-3 py-2 text-sm',
              isCurrent
                ? 'border-primary bg-primary-50/50'
                : 'cursor-pointer border-border bg-white hover:border-border hover:bg-gray-50',
              isPaid && !isCurrent && 'opacity-80'
            )}
          >
            <div className="min-w-0 flex-1">
              <span
                className={cn(
                  'truncate font-medium',
                  isCurrent ? 'text-primary' : 'text-gray-900'
                )}
              >
                {invoice.name}
              </span>
              <div className="mt-0.5 flex flex-wrap items-center gap-2 text-xs text-gray-500">
                {invoice.is_original && <span>{t('bill_split.original_bill')}</span>}
                {isCurrent && <span>{t('bill_split.current_bill')}</span>}
                {isPaid ? (
                  <span>{t('bill_split.paid_bill')}</span>
                ) : (
                  !isCurrent && <span>{t('bill_split.open_bill')}</span>
                )}
                <span>
                  {t('bill_split.split_indicator', {
                    index: invoice.split_index,
                    total: invoice.split_total,
                  })}
                </span>
                {(invoice.customer_name || invoice.customer) && (
                  <span className="truncate">{invoice.customer_name || invoice.customer}</span>
                )}
              </div>
            </div>
            <span className="ms-3 shrink-0 font-semibold text-gray-900 tabular-nums">
              {formatCurrency(invoice.rounded_total)}
            </span>
          </div>
        );
      })}
    </div>
  );

  if (loading) {
    return (
      <div className="mb-6 flex items-center gap-2 text-sm text-gray-500">
        <Spinner className="h-4 w-4" hideMessage  message={t('common.loading')} />
        {t('common.loading')}
      </div>
    );
  }

  if (invoices.length < 2) {
    return null;
  }

  if (compact) {
    const Chevron = expanded ? ChevronUp : ChevronDown;
    const current = invoices[currentIndex];
    return (
      <div className="mb-6 rounded-lg border border-primary-200 bg-primary-50/60">
        <button
          type="button"
          className="flex min-h-11 w-full items-center gap-2 px-3 text-start text-sm font-medium text-gray-900"
          aria-expanded={expanded}
          onClick={() => setExpanded(value => !value)}
        >
          <Link2 className="h-4 w-4 shrink-0 text-gray-500" />
          <span className="truncate">
            {t('bill_split.related_bills')}
            {current && ` \u00b7 ${t('bill_split.split_indicator', {
              index: current.split_index,
              total: current.split_total,
            })}`}
          </span>
          <Chevron className="ms-auto h-4 w-4 shrink-0 text-gray-500" />
        </button>
        {expanded && <div className="px-2 pb-2">{siblingList}</div>}
      </div>
    );
  }

  return (
    <div className="mb-6 rounded-lg border-2 border-primary-200 bg-primary-50/60 p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Link2 className="h-4 w-4 text-gray-500" />
          <h3 className="text-sm font-semibold text-gray-900">{t('bill_split.related_bills')}</h3>
        </div>
        <div className="flex items-center gap-1">
          {originalInvoice && originalInvoice.name !== invoiceName && (
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="h-7 text-xs"
              onClick={() => onOpenInvoice(originalInvoice)}
            >
              {t('bill_split.open_original')}
            </Button>
          )}
          <Button
            type="button"
            variant="outline"
            size="icon"
            className="h-7 w-7"
            disabled={currentIndex <= 0}
            onClick={() => openSiblingAtOffset(-1)}
            aria-label={t('bill_split.prev_bill')}
          >
            <ChevronLeft className="h-4 w-4" />
          </Button>
          <Button
            type="button"
            variant="outline"
            size="icon"
            className="h-7 w-7"
            disabled={currentIndex < 0 || currentIndex >= invoices.length - 1}
            onClick={() => openSiblingAtOffset(1)}
            aria-label={t('bill_split.next_bill')}
          >
            <ChevronRight className="h-4 w-4" />
          </Button>
        </div>
      </div>
      {siblingList}
    </div>
  );
};

export default SplitGroupPanel;
