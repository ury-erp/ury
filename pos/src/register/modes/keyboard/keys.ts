export type KeyAction =
  | 'hold' | 'new' | 'type' | 'table' | 'note' | 'discount'
  | 'send' | 'print' | 'pay' | 'customer' | 'open' | 'options' | 'more';

export interface Shortcut {
  action: KeyAction;
  labelKey: string;
  /** Function key; the Alt key works too, for keyboards where F-keys need Fn (Mac). */
  fkey?: string;
  /** `KeyboardEvent.code`, so Option on a Mac does not change the letter. */
  alt: string;
}

// F5, F11 and F12 stay with the browser; so do Alt+D, Alt+E and Alt+F.
export const SHORTCUTS: Shortcut[] = [
  { action: 'hold', labelKey: 'register_extras.hold', fkey: 'F1', alt: 'KeyH' },
  { action: 'new', labelKey: 'cart.new_order', fkey: 'F2', alt: 'KeyN' },
  { action: 'type', labelKey: 'bill_header.order_type', fkey: 'F3', alt: 'KeyT' },
  { action: 'table', labelKey: 'register_keys.table', fkey: 'F4', alt: 'KeyB' },
  { action: 'note', labelKey: 'register_keys.note', fkey: 'F6', alt: 'KeyM' },
  { action: 'discount', labelKey: 'payment.discount', fkey: 'F7', alt: 'KeyI' },
  { action: 'send', labelKey: 'register_extras.send', fkey: 'F8', alt: 'KeyS' },
  { action: 'print', labelKey: 'order.print', fkey: 'F9', alt: 'KeyP' },
  { action: 'pay', labelKey: 'payment.pay', fkey: 'F10', alt: 'KeyY' },
  { action: 'customer', labelKey: 'register_keys.customer', alt: 'KeyC' },
  { action: 'open', labelKey: 'register_keys.open_bill', alt: 'KeyR' },
  { action: 'options', labelKey: 'register_keys.options', alt: 'KeyO' },
  { action: 'more', labelKey: 'bill_actions.more', alt: 'KeyA' },
];

export const findShortcut = (event: KeyboardEvent): Shortcut | undefined => {
  if (event.ctrlKey || event.metaKey || event.shiftKey) return undefined;
  return SHORTCUTS.find(entry => (event.altKey ? event.code === entry.alt : event.key === entry.fkey));
};
