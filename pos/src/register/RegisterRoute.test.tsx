import { act, fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import RegisterRoute from './RegisterRoute';
import { modeOverrideKey, useRegisterMode } from './mode-store';
import { resolveMode } from './modes';
import { usePOSStore } from '../store/pos-store';
import { useRootStore } from '../store/root-store';

vi.mock('../i18n', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../i18n')>()),
  t: (key: string) => key,
}));
vi.mock('../pages/POS', () => ({ default: () => <div>standard screen</div> }));
vi.mock('./modes/tiles', () => ({ default: () => <div>tiles screen</div> }));
vi.mock('./modes/floor', () => ({ default: () => <div>floor screen</div> }));
vi.mock('./modes/classic', () => ({
  default: () => {
    throw new Error('broken');
  },
}));

let switchTo: ReturnType<typeof useRegisterMode>['setMode'];
function Switcher() {
  switchTo = useRegisterMode().setMode;
  return null;
}

const setProfile = (mode: string, allow = 1) =>
  usePOSStore.setState({
    posProfile: { name: 'Main', custom_pos_mode: mode, custom_allow_pos_mode_change: allow } as never,
  });

const renderRoute = () =>
  render(
    <>
      <Switcher />
      <RegisterRoute />
    </>
  );

describe('RegisterRoute', () => {
  beforeEach(() => {
    localStorage.clear();
    useRootStore.setState({ user: { name: 'cashier@example.com', roles: [] } });
  });

  it('falls back to Standard for a blank or unknown mode', () => {
    expect(resolveMode('')).toBe('Standard');
    expect(resolveMode(undefined)).toBe('Standard');
    expect(resolveMode('Kiosk')).toBe('Standard');
    setProfile('Kiosk');
    renderRoute();
    expect(screen.getByText('standard screen')).toBeInTheDocument();
  });

  it('keeps the cart when the mode changes', async () => {
    const cart = [{ id: 'TEA', name: 'Tea', quantity: 2 }] as never;
    setProfile('Tiles');
    usePOSStore.setState({ activeOrders: cart });
    renderRoute();
    expect(await screen.findByText('tiles screen')).toBeInTheDocument();

    act(() => switchTo('Floor'));
    expect(await screen.findByText('floor screen')).toBeInTheDocument();
    act(() => switchTo('Standard'));
    expect(screen.getByText('standard screen')).toBeInTheDocument();
    expect(usePOSStore.getState().activeOrders).toBe(cart);
  });

  it('keys the device override by profile and user', () => {
    setProfile('Standard');
    renderRoute();
    act(() => switchTo('Floor'));
    expect(localStorage.getItem(modeOverrideKey('Main', 'cashier@example.com'))).toBe('Floor');
    expect(localStorage.getItem(modeOverrideKey('Main', 'other@example.com'))).toBeNull();
  });

  it('ignores the device override when changing is not allowed', () => {
    localStorage.setItem(modeOverrideKey('Main', 'cashier@example.com'), 'Floor');
    setProfile('Standard', 0);
    renderRoute();
    act(() => switchTo('Tiles'));
    expect(screen.getByText('standard screen')).toBeInTheDocument();
    expect(localStorage.getItem(modeOverrideKey('Main', 'cashier@example.com'))).toBe('Floor');
  });

  it('offers the standard screen when a mode fails', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    setProfile('Classic');
    renderRoute();
    fireEvent.click(await screen.findByText('pos_mode.use_standard'));
    expect(screen.getByText('standard screen')).toBeInTheDocument();
  });
});
