import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import HomeRedirect from './HomeRedirect';
import { usePOSStore } from '../store/pos-store';
import { useRootStore } from '../store/root-store';

const check = vi.hoisted(() => vi.fn());
vi.mock('../lib/pos-opening-api', () => ({ checkPOSOpening: check }));

const renderHome = () =>
  render(
    <MemoryRouter>
      <Routes>
        <Route index element={<HomeRedirect />} />
        <Route path="/orders" element={<div>orders</div>} />
        <Route path="/dashboard" element={<div>dashboard</div>} />
      </Routes>
    </MemoryRouter>
  );

describe('HomeRedirect', () => {
  beforeEach(() => {
    check.mockReset().mockResolvedValue({ message: [{ name: 'OPEN-1', pos_profile: 'Main' }] });
    usePOSStore.setState({
      posProfile: { name: 'Main', role_allowed_for_billing: [{ role: 'URY Cashier' }] } as never,
    });
    useRootStore.setState({ user: { name: 'c@example.com', roles: ['URY Cashier'] } });
  });

  it('sends a cashier with an open shift to Orders', async () => {
    renderHome();
    expect(await screen.findByText('orders')).toBeInTheDocument();
  });

  it('keeps the dashboard without an open shift', async () => {
    check.mockResolvedValue({ message: [] });
    renderHome();
    expect(await screen.findByText('dashboard')).toBeInTheDocument();
  });

  it('keeps the dashboard for a user who cannot bill', async () => {
    useRootStore.setState({ user: { name: 'w@example.com', roles: ['URY Captain'] } });
    renderHome();
    expect(await screen.findByText('dashboard')).toBeInTheDocument();
    expect(check).not.toHaveBeenCalled();
  });
});
