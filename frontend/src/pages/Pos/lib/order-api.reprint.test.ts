import { beforeEach, describe, expect, it, vi } from 'vitest';

// Plain stub instead of vi.fn(): a vi.fn() returning a rejected promise is
// reported as an unhandled rejection by this Vitest setup.
const calls: unknown[][] = [];
let respond: () => Promise<unknown> = () => Promise.resolve({ message: 'Success' });
vi.mock('@ury/core', () => ({
  call: {
    post: (...args: unknown[]) => {
      calls.push(args);
      return respond();
    },
  },
}));

import { reprintKot } from './order-api';

async function rejectionOf(promise: Promise<unknown>): Promise<Error> {
  try {
    await promise;
  } catch (error) {
    expect(error).toBeInstanceOf(Error);
    return error as Error;
  }
  throw new Error('expected reprintKot to reject');
}

describe('reprintKot', () => {
  beforeEach(() => {
    calls.length = 0;
  });

  it('calls the reprint endpoint and resolves on Success', async () => {
    respond = () => Promise.resolve({ message: 'Success' });
    await expect(reprintKot('INV-1')).resolves.toBeUndefined();
    expect(calls).toEqual([['ury.ury.api.ury_kot_reprint.reprint_kot', { invoice_number: 'INV-1' }]]);
  });

  it('rejects with the reason when no printer is configured', async () => {
    respond = () => Promise.resolve({ message: 'Failure: No KOT reprint printers configured' });
    expect((await rejectionOf(reprintKot('INV-1'))).message).toBe('No KOT reprint printers configured');
  });

  it('rejects when every print failed', async () => {
    respond = () => Promise.resolve({ message: 'Failure: KOT reprint could not be sent to any printer' });
    expect((await rejectionOf(reprintKot('INV-1'))).message).toBe('KOT reprint could not be sent to any printer');
  });

  it('surfaces the server message on a permission error', async () => {
    const serverError = {
      _server_messages: JSON.stringify([
        JSON.stringify({ message: "Not permitted to reprint KOT for another Captain's order." }),
      ]),
    };
    respond = () => Promise.reject(serverError);
    expect((await rejectionOf(reprintKot('INV-1'))).message).toBe(
      "Not permitted to reprint KOT for another Captain's order."
    );
  });

  it('falls back to a generic message', async () => {
    respond = () => Promise.reject({});
    expect((await rejectionOf(reprintKot('INV-1'))).message).toBe('Failed to reprint KOT.');
  });
});
