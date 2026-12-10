import React, { useEffect, useState } from 'react';
import { useRootStore } from '../store/root-store';
import { Button } from '@ury/ui';
import { Spinner } from '@ury/ui';
import { RefreshCw } from 'lucide-react';
import { t } from '../i18n';
import { hasPOSCashierRole } from '../lib/roles';
import POSAccessRestricted from './POSAccessRestricted';

interface Props {
  children: React.ReactNode;
}

const AuthGuard: React.FC<Props> = ({ children }) => {
  const { 
    checkAuth, 
    user, 
    isLoading: authLoading, 
    error: authError,
    fetchPosProfile,
    posProfile,
    isLoading: configLoading,
    error: configError,
    hasAccess,
    allowedRoles,
  } = useRootStore();

  // State to track if we're rechecking permissions
  const [isRechecking, setIsRechecking] = useState(false);

  useEffect(() => {
    // Start auth check
    checkAuth();
  }, [checkAuth]);

  // Only cashiers may proceed into the POS; fetch profile only for authorized users.
  useEffect(() => {
    if (user && hasPOSCashierRole(user.roles)) {
      fetchPosProfile();
    }
  }, [user, fetchPosProfile]);

  const isCashier = user ? hasPOSCashierRole(user.roles) : false;

  // Show loading state while either auth or config is loading
  if (authLoading || (isCashier && configLoading) || isRechecking) {
    return (
      <div className="min-h-screen">
        <Spinner  message={t('common.loading')} />
      </div>
    );
  }

  if (authError) {
    return (
      <div className="flex items-center justify-center min-h-screen">
        <div className="text-center">
          <div className="text-red-600 text-xl mb-4">⚠️</div>
          <h2 className="text-xl font-semibold text-gray-800 mb-2">{t('auth.access_denied')}</h2>
          <p className="text-gray-600">{authError}</p>
        </div>
      </div>
    );
  }

  if (!user) {
    // The checkAuth function will handle the redirect to login
    return null;
  }

  if (!isCashier) {
    return <POSAccessRestricted roles={user.roles} />;
  }

  if (configError) {
    return (
      <div className="flex items-center justify-center min-h-screen">
        <div className="text-center">
          <div className="text-red-600 text-xl mb-4">⚠️</div>
          <h2 className="text-xl font-semibold text-gray-800 mb-2">{t('auth.access_denied')}</h2>
          <p className="text-gray-600">{configError}</p>
        </div>
      </div>
    );
  }

  if (!posProfile) {
    return (
      <div className="flex items-center justify-center min-h-screen">
        <div className="text-center">
          <div className="text-amber-600 text-xl mb-4">⚠️</div>
          <h2 className="text-xl font-semibold text-gray-800 mb-2">{t('auth.configuration_error')}</h2>
          <p className="text-gray-600">{t('auth.profile_not_found')}</p>
        </div>
      </div>
    );
  }

  if (!hasAccess) {
    return (
      <div className="flex items-center justify-center min-h-screen">
        <div className="text-center">
          <div className="text-amber-600 text-xl mb-4">🔒</div>
          <h2 className="text-xl font-semibold text-gray-800 mb-2">{t('auth.permission_required')}</h2>
          <p className="text-gray-600">{t('auth.no_permission')}</p>
          <p className="text-sm text-gray-500 mt-2">{t('auth.required_roles', { roles: allowedRoles.join(', ') })}</p>
          <Button 
            variant="outline"
            className="mt-4"
            onClick={async () => {
              setIsRechecking(true);
              try {
                await fetchPosProfile(true); // Force refresh the POS profile
              } finally {
                setIsRechecking(false);
              }
            }}
          >
            <RefreshCw className="w-4 h-4 me-2" />
            {t('auth.recheck')}
          </Button>
        </div>
      </div>
    );
  }

  return <>{children}</>;
};

export default AuthGuard; 