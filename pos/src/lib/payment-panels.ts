/**
 * Payment dialog extension point. An installed app registers a panel with the `ury_payment_panels` hook; the server lists it in
 * `frappe.boot.ury_payment_panels` and the dialog loads its script on demand. Nothing is requested when no panel is registered.
 *
 * The script is a plain ES module exporting `mount(element, context)`. It draws into `element` itself (so it does not share
 * React with the POS) and returns `{ update(context), unmount() }`.
 */

export interface PaymentPanelEntry {
  name: string;
  /** Always under `/assets/` (checked on the server). */
  script: string;
}

export interface PaymentPanelContext {
  invoice: string;
  /** The customer on the bill. */
  customer: string;
  /** True while the dialog is taking the payment. */
  disabled: boolean;
  language: string;
  direction: 'ltr' | 'rtl';
  /** Report the discount the panel's app has put on the draft invoice (0 = none). It replaces the cashier's own discount. */
  setDiscount: (change: { amount: number; roundedTotal?: number | null; initial?: boolean }) => void;
  /** The panel's app attached another customer to the bill. */
  setCustomer: (customer: string) => void;
  /** Opaque data sent to the server as part of `extension_payload` under this panel's name (undefined clears it). */
  setPayload: (payload: unknown) => void;
}

export interface PaymentPanelHandle {
  update?: (context: PaymentPanelContext) => void;
  unmount?: () => void;
}

export interface PaymentPanelModule {
  mount: (element: HTMLElement, context: PaymentPanelContext) => PaymentPanelHandle | void;
}

/** Panels the server registered for this page; empty when no app registers one. */
export function getRegisteredPaymentPanels(): PaymentPanelEntry[] {
  if (typeof window === 'undefined') return [];
  const boot = (window as unknown as { frappe?: { boot?: { ury_payment_panels?: unknown } } }).frappe?.boot;
  const list = boot?.ury_payment_panels;
  if (!Array.isArray(list)) return [];
  return list.filter(
    (p): p is PaymentPanelEntry =>
      !!p && typeof p.name === 'string' && typeof p.script === 'string' && p.script.startsWith('/assets/'),
  );
}
