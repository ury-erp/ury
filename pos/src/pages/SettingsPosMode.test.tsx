import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import SettingsPosMode from './SettingsPosMode';
import { modeOverrideKey } from '../register/mode-store';
import { usePOSStore } from '../store/pos-store';
import { useRootStore } from '../store/root-store';

vi.mock('../i18n', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../i18n')>()),
  t: (key: string) => key,
}));

const setProfile = (allow: number) =>
  usePOSStore.setState({
    posProfile: { name: 'Main', custom_pos_mode: 'Tiles', custom_allow_pos_mode_change: allow } as never,
  });

const card = (id: string) => screen.getByRole('button', { name: new RegExp(`pos_mode.${id}.name`) });

describe('SettingsPosMode', () => {
  beforeEach(() => {
    localStorage.clear();
    useRootStore.setState({ user: { name: 'c@example.com', roles: [] } });
  });

  it('switches the mode on this device', () => {
    setProfile(1);
    render(<SettingsPosMode />);
    expect(screen.getAllByRole('button')).toHaveLength(5);
    fireEvent.click(card('keyboard'));
    expect(card('keyboard')).toHaveAttribute('aria-pressed', 'true');
    expect(localStorage.getItem(modeOverrideKey('Main', 'c@example.com'))).toBe('Keyboard');
  });

  it('shows that the manager set the mode', () => {
    setProfile(0);
    render(<SettingsPosMode />);
    expect(screen.getByText('pos_mode.set_by_manager')).toBeInTheDocument();
    expect(card('keyboard')).toBeDisabled();
    expect(card('tiles')).toHaveAttribute('aria-pressed', 'true');
  });
});
