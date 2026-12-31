import { afterEach, describe, expect, it } from 'vitest';
import { getRegisteredPaymentPanels } from './payment-panels';

const boot = (value: unknown) => ((window as any).frappe = { boot: { ury_payment_panels: value } });

describe('getRegisteredPaymentPanels', () => {
  afterEach(() => delete (window as any).frappe);

  it('is empty without boot data or a list', () => {
    expect(getRegisteredPaymentPanels()).toEqual([]);
    boot(undefined);
    expect(getRegisteredPaymentPanels()).toEqual([]);
    boot('nope');
    expect(getRegisteredPaymentPanels()).toEqual([]);
  });

  it('keeps well-formed entries under /assets/ only', () => {
    boot([
      { name: 'a', script: '/assets/a/panel.js' },
      { name: 'b', script: 'https://elsewhere.example/b.js' },
      { name: 'c' },
      null,
    ]);
    expect(getRegisteredPaymentPanels()).toEqual([{ name: 'a', script: '/assets/a/panel.js' }]);
  });
});
