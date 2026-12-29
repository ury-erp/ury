import { useEffect, useState } from 'react';
import { Navigate } from 'react-router-dom';
import { checkPOSOpening } from '../lib/pos-opening-api';
import { usePOSStore } from '../store/pos-store';
import { useRootStore } from '../store/root-store';
import { canBill } from './engine/billing-role';

/** Cashiers with an open shift start on Orders (PR 500); everyone else on the dashboard. */
export default function HomeRedirect() {
  const posProfile = usePOSStore((s) => s.posProfile);
  const isInitializing = usePOSStore((s) => s.isInitializing);
  const user = useRootStore((s) => s.user);
  const [home, setHome] = useState<'/orders' | '/dashboard' | null>(null);

  const mayBill = Boolean(posProfile && user) && canBill(posProfile, user?.roles, user?.name);
  const waiting = !posProfile && isInitializing;
  const profileName = posProfile?.name;
  const userName = user?.name;

  useEffect(() => {
    if (waiting) return;
    if (!mayBill) {
      setHome('/dashboard');
      return;
    }
    let cancelled = false;
    checkPOSOpening(userName)
      .then(({ message }) => {
        const open = Array.isArray(message)
          && message.some((entry) => (entry as { pos_profile?: string }).pos_profile === profileName);
        if (!cancelled) setHome(open ? '/orders' : '/dashboard');
      })
      .catch(() => {
        if (!cancelled) setHome('/dashboard');
      });
    return () => {
      cancelled = true;
    };
  }, [waiting, mayBill, userName, profileName]);

  return home ? <Navigate to={home} replace /> : null;
}
