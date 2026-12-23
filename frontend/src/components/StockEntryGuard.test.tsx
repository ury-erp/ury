import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { StockEntryGuard } from './StockEntryGuard';

const auth = vi.hoisted(() => ({ isLoading: false, roles: [] as string[] }));
vi.mock('../store/useAuth', () => ({ useAuth: () => auth }));

describe('StockEntryGuard', () => {
  afterEach(cleanup);

  it.each(['URY Department Head', 'URY Manager', 'Stock Manager'])('admits %s', (role) => {
    auth.roles = [role];
    render(<StockEntryGuard>page</StockEntryGuard>);
    expect(screen.getByText('page')).toBeInTheDocument();
  });

  it('refuses other roles', () => {
    auth.roles = ['URY Cashier'];
    render(<StockEntryGuard>page</StockEntryGuard>);
    expect(screen.queryByText('page')).toBeNull();
    expect(screen.getByText('Access Denied')).toBeInTheDocument();
  });
});
