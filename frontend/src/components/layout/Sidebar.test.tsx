import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { Sidebar } from './Sidebar';

const auth = vi.hoisted(() => ({ isManager: false, roles: [] as string[] }));
vi.mock('../../store/useAuth', () => ({ useAuth: () => auth }));
vi.mock('./DayStatusCard', () => ({ DayStatusCard: () => <div data-testid="day-status" /> }));
vi.mock('../../i18n', () => ({ __: (s: string) => s }));

const renderSidebar = () =>
  render(
    <MemoryRouter initialEntries={['/production-board']}>
      <Sidebar />
    </MemoryRouter>,
  );

describe('Sidebar', () => {
  afterEach(() => {
    cleanup();
    window.localStorage.clear();
    vi.unstubAllGlobals();
  });

  it('shows only the Production Board to a Department Head who is not a manager', () => {
    auth.isManager = false;
    auth.roles = ['URY Department Head'];
    renderSidebar();
    expect(screen.getByRole('link', { name: /Production Board/ })).toHaveAttribute('href', '/production-board');
    expect(screen.queryByRole('link', { name: /Sales Plan/ })).toBeNull();
    expect(screen.queryByRole('link', { name: /Requirements/ })).toBeNull();
    expect(screen.queryByTestId('day-status')).toBeNull();
  });

  it('keeps the full menu, including the Production Board, for a manager', () => {
    auth.isManager = true;
    auth.roles = ['URY Manager'];
    renderSidebar();
    expect(screen.getByRole('link', { name: /Production Board/ })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /Sales Plan/ })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /Requirements/ })).toBeInTheDocument();
  });

  it('keeps the mobile rail compact without overwriting the desktop preference', () => {
    const viewport = Object.assign(new EventTarget(), { matches: true });
    vi.stubGlobal('matchMedia', vi.fn(() => viewport));
    window.localStorage.setItem('ury.sidebar.collapsed', 'false');

    renderSidebar();

    expect(screen.getByRole('complementary')).toHaveClass('w-16');
    expect(screen.getByRole('link', { name: 'Service Board' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Expand sidebar' })).toBeNull();
    expect(window.localStorage.getItem('ury.sidebar.collapsed')).toBe('false');

    act(() => {
      viewport.matches = false;
      viewport.dispatchEvent(new Event('change'));
    });

    expect(screen.getByRole('complementary')).toHaveClass('w-[232px]');
    expect(screen.getByRole('button', { name: 'Collapse sidebar' })).toBeInTheDocument();
  });
});
