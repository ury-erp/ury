import React, { useEffect, useRef } from 'react';
import { getActiveDirection, getActiveLanguage } from '../i18n';
import type { PaymentPanelContext, PaymentPanelEntry, PaymentPanelHandle, PaymentPanelModule } from '../lib/payment-panels';

interface PaymentPanelSlotProps {
  panels: PaymentPanelEntry[];
  invoice: string;
  customer: string;
  disabled: boolean;
  onDiscount: PaymentPanelContext['setDiscount'];
  onCustomer: PaymentPanelContext['setCustomer'];
  onPayload: (panel: string, payload: unknown) => void;
}

const PanelHost: React.FC<Omit<PaymentPanelSlotProps, 'panels'> & { panel: PaymentPanelEntry }> = ({
  panel,
  invoice,
  customer,
  disabled,
  onDiscount,
  onCustomer,
  onPayload,
}) => {
  const element = useRef<HTMLDivElement>(null);
  const handle = useRef<PaymentPanelHandle | void>(undefined);
  const callbacks = useRef({ onDiscount, onCustomer, onPayload });
  callbacks.current = { onDiscount, onCustomer, onPayload };
  const context = (): PaymentPanelContext => ({
    invoice,
    customer,
    disabled,
    language: getActiveLanguage(),
    direction: getActiveDirection(),
    setDiscount: (change) => callbacks.current.onDiscount(change),
    setCustomer: (value) => callbacks.current.onCustomer(value),
    setPayload: (payload) => callbacks.current.onPayload(panel.name, payload),
  });
  const latest = useRef(context);
  latest.current = context;

  useEffect(() => {
    let cancelled = false;
    import(/* @vite-ignore */ panel.script)
      .then((mod: PaymentPanelModule) => {
        if (cancelled || !element.current) return;
        handle.current = mod.mount(element.current, latest.current());
      })
      .catch((err) => console.error(`Payment panel "${panel.name}" failed to load`, err));
    return () => {
      cancelled = true;
      handle.current?.unmount?.();
      handle.current = undefined;
    };
  }, [panel.script, panel.name, invoice]);

  useEffect(() => {
    handle.current?.update?.(latest.current());
  }, [customer, disabled]);

  return <div ref={element} data-payment-panel={panel.name} />;
};

/** Hosts the panels that installed apps registered for the payment dialog. Loaded lazily, only when a panel is registered. */
const PaymentPanelSlot: React.FC<PaymentPanelSlotProps> = ({ panels, ...rest }) => (
  <>
    {panels.map((panel) => (
      <PanelHost key={panel.name} panel={panel} {...rest} />
    ))}
  </>
);

export default PaymentPanelSlot;
