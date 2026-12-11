import { ShieldAlert, LayoutDashboard, Utensils } from 'lucide-react';
import { Button } from '@ury/ui';
import { t } from '../i18n';
import { useCaptainContext } from '../captain/hooks/useCaptainContext';

const SERVE_FIXED_ROLES = ['URY Captain', 'URY Cashier', 'URY Manager'];

const getDashboardUrl = (roles: string[]): string => {
  if (roles.includes('URY Manager')) {
    return '/ury/dashboard';
  }
  if (roles.includes('URY Department Head')) {
    return '/ury/production-board';
  }

  const bootHome = (window as unknown as { frappe?: { boot?: { ury_role_home_page?: string } } })?.frappe?.boot?.ury_role_home_page;
  if (bootHome && !bootHome.startsWith('/pos')) {
    return bootHome;
  }

  return '/app';
};

const canAccessServe = (roles: string[], context: ReturnType<typeof useCaptainContext>['context']): boolean => {
  if (!context?.branch || !context.pos_profile) {
    return false;
  }

  const hasFixedServeRole =
    roles.includes('Administrator') ||
    roles.includes('System Manager') ||
    SERVE_FIXED_ROLES.some((r) => roles.includes(r));

  const hasCapabilityGrant =
    Boolean(context.pos_profile.role_allowed_for_billing) ||
    Boolean(context.pos_profile.transfer_role_permissions);

  return hasFixedServeRole || hasCapabilityGrant;
};

interface POSAccessRestrictedProps {
  roles: string[];
}

const POSAccessRestricted: React.FC<POSAccessRestrictedProps> = ({ roles }) => {
  const { capabilities, branch, context, isLoading, error } = useCaptainContext();

  const dashboardUrl = getDashboardUrl(roles);
  const showServeLink =
    !isLoading &&
    !error &&
    Boolean(branch) &&
    canAccessServe(roles, context) &&
    Boolean(capabilities?.canTakeTableOrders);

  return (
    <div className="min-h-screen flex items-center justify-center bg-gray-50 p-6">
      <div className="bg-white rounded-lg p-8 max-w-md w-full shadow-xl text-center">
        <div className="mx-auto flex items-center justify-center h-16 w-16 rounded-full mb-6 bg-red-100">
          <ShieldAlert className="h-8 w-8 text-red-600" />
        </div>

        <h2 className="text-2xl font-bold text-gray-900 mb-4">{t('auth.permission_required')}</h2>

        <p className="text-gray-600 mb-8 text-lg">{t('auth.pos_access_restricted_message')}</p>

        <div className="space-y-3">
          <Button
            onClick={() => {
              window.location.href = dashboardUrl;
            }}
            className="w-full bg-blue-600 hover:bg-blue-700 text-white font-medium py-3 px-6 rounded-lg transition-colors duration-200"
          >
            <LayoutDashboard className="w-5 h-5 me-2" />
            {t('auth.back_to_dashboard')}
          </Button>

          {showServeLink && (
            <Button
              onClick={() => {
                window.location.href = '/ury/serve';
              }}
              variant="outline"
              className="w-full border-border text-gray-700 hover:bg-gray-50 font-medium py-3 px-6 rounded-lg transition-colors duration-200"
            >
              <Utensils className="w-5 h-5 me-2" />
              {t('auth.go_to_ury_serve')}
            </Button>
          )}
        </div>
      </div>
    </div>
  );
};

export default POSAccessRestricted;
