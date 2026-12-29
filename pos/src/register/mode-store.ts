import { create } from 'zustand';
import { usePOSStore } from '../store/pos-store';
import { useRootStore } from '../store/root-store';
import { isPosModeId, resolveMode, type PosModeId } from './modes';

/** The override itself lives in localStorage; this only tells subscribers to read it again. */
const useModeRevision = create<{ revision: number }>(() => ({ revision: 0 }));

export const modeOverrideKey = (profile: string, user: string) =>
  `ury_pos_mode:${window.location.host}:${profile}:${user}`;

const readOverride = (key: string): string | null => {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
};

/** The register mode for this device: the user's own choice when allowed, else the profile's. */
export function useRegisterMode() {
  const posProfile = usePOSStore((s) => s.posProfile);
  const user = useRootStore((s) => s.user);
  useModeRevision((s) => s.revision);

  const managerMode = resolveMode(posProfile?.custom_pos_mode);
  const canChange = Number(posProfile?.custom_allow_pos_mode_change) === 1;
  const key = posProfile?.name && user?.name ? modeOverrideKey(posProfile.name, user.name) : null;
  const override = canChange && key ? readOverride(key) : null;

  const setMode = (next: PosModeId) => {
    if (!canChange || !key) return;
    try {
      // Choosing the manager's mode clears the override, so later changes by the manager apply.
      if (next === managerMode) localStorage.removeItem(key);
      else localStorage.setItem(key, next);
    } catch (error) {
      console.error('Failed to save the POS mode:', error);
    }
    useModeRevision.setState((s) => ({ revision: s.revision + 1 }));
  };

  return { mode: isPosModeId(override) ? override : managerMode, managerMode, canChange, setMode };
}
