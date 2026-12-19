import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';

const auth = vi.hoisted(() => ({ isLoading: false, isManager: false, roles: [] as string[] }));
vi.mock('../store/useAuth', () => ({ useAuth: () => auth }));
vi.mock('../i18n', () => ({ __: (s: string) => s }));

import { Landing } from './Landing';
import { roleHomePage } from '../lib/roleHomePage';

const renderLanding = () =>
  render(
    <MemoryRouter initialEntries={['/']}>
      <Routes>
        <Route path="/" element={<Landing />} />
        <Route path="/dashboard" element={<div>manager dashboard</div>} />
        <Route path="/pos/dashboard" element={<div>pos dashboard</div>} />
        <Route path="/production-board" element={<div>production board</div>} />
      </Routes>
    </MemoryRouter>
  );

describe('Landing while /ury/pos is blocked', () => {
  it('shows an access message to a non-manager instead of redirecting to POS', () => {
    auth.isManager = false;
    auth.roles = ['Employee'];
    renderLanding();
    expect(screen.getByText('You do not have access to this page.')).toBeInTheDocument();
    expect(screen.queryByText('pos dashboard')).toBeNull();
  });

  it('still sends a manager to the dashboard', () => {
    auth.isManager = true;
    auth.roles = ['URY Manager', 'URY Department Head'];
    renderLanding();
    expect(screen.getByText('manager dashboard')).toBeInTheDocument();
  });

  it('sends a URY Department Head to the Production Board', () => {
    auth.isManager = false;
    auth.roles = ['URY Department Head'];
    renderLanding();
    expect(screen.getByText('production board')).toBeInTheDocument();
  });
});

describe('Landing for cashiers and captains', () => {
  const replace = vi.fn();

  afterEach(() => {
    replace.mockReset();
    vi.unstubAllGlobals();
  });

  const renderWithReplace = () => {
    vi.stubGlobal('location', { ...window.location, replace });
    return renderLanding();
  };

  it('sends a URY Cashier to the standalone POS', () => {
    auth.isManager = false;
    auth.roles = ['URY Cashier'];
    renderWithReplace();
    expect(replace).toHaveBeenCalledWith('/pos');
    expect(screen.queryByText('You do not have access to this page.')).toBeNull();
  });

  it('sends a URY Captain to Serve', () => {
    auth.isManager = false;
    auth.roles = ['URY Captain'];
    renderWithReplace();
    expect(replace).toHaveBeenCalledWith('/ury/serve');
    expect(screen.queryByText('You do not have access to this page.')).toBeNull();
  });

  it('keeps a manager who is also a captain inside the app', () => {
    auth.isManager = true;
    auth.roles = ['URY Manager', 'URY Captain'];
    renderWithReplace();
    expect(replace).not.toHaveBeenCalled();
    expect(screen.getByText('manager dashboard')).toBeInTheDocument();
  });

  it('keeps a department head who is also a cashier inside the app', () => {
    auth.isManager = false;
    auth.roles = ['URY Department Head', 'URY Cashier'];
    renderWithReplace();
    expect(replace).not.toHaveBeenCalled();
    expect(screen.getByText('production board')).toBeInTheDocument();
  });
});

describe('roleHomePage', () => {
  it('matches the Desk login order: cashier before captain', () => {
    expect(roleHomePage(['URY Captain', 'URY Cashier'])).toBe('/pos');
    expect(roleHomePage(['URY Captain'])).toBe('/ury/serve');
    expect(roleHomePage(['Employee'])).toBeNull();
  });
});
