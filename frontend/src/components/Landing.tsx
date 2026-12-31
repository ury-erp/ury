import { Navigate } from 'react-router-dom';
import { useAuth } from '../store/useAuth';
import { __ } from '../i18n';
import { URY_POS_ROUTES_ENABLED } from '../lib/posRouteBlock';
import { roleHomePage } from '../lib/roleHomePage';
import { NoAccess } from './NoAccess';
import { hasChefUiRole } from './production/chefRoles';

/**
 * Client-side-only role-aware landing redirect for the bare root URL ("/").
 *
 * This sits OUTSIDE `RoleGuard` (see App.tsx). It only decides WHICH area to
 * send the user into:
 * - manager-ish roles (per `useAuth`'s `isManager`) go to `/dashboard`, the
 *   `RoleGuard`-protected manager area;
 * - Chef UI roles without manager access go to `/production-board`;
 * - everyone else would go to `/pos/dashboard`, but while `/ury/pos` is
 *   blocked (see lib/posRouteBlock.ts) cashiers and captains are sent to
 *   their own apps outside this SPA (`/pos` and `/ury/serve`, see
 *   lib/roleHomePage.ts) and any other role gets `<NoAccess />`.
 *
 * It does NOT perform the real permission check for any area -- `RoleGuard`
 * still guards the manager routes and each app guards its own routes; this
 * component is purely a routing convenience for whoever lands on "/" without
 * a more specific URL.
 */
export function Landing() {
  const { isLoading, isManager, roles } = useAuth();

  if (isLoading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-background">
        <div className="flex flex-col items-center gap-3">
          <div className="w-8 h-8 border-4 border-primary border-t-transparent rounded-full animate-spin" />
          <p className="text-sm text-muted-foreground">{__('Loading…')}</p>
        </div>
      </div>
    );
  }

  if (isManager) {
    return <Navigate to="/dashboard" replace />;
  }

  // URY Department Head (and other Chef UI roles without manager access) land
  // on the Production Board.
  if (hasChefUiRole(roles)) {
    return <Navigate to="/production-board" replace />;
  }

  // BLOCKED FOR NOW: non-managers (e.g. a cashier opening the URY app from /desk) used to be
  // sent to /pos/dashboard. That area is blocked for everyone (see lib/posRouteBlock.ts).
  if (!URY_POS_ROUTES_ENABLED) {
    // Cashiers and captains work in their own apps outside this SPA. Send them
    // there, as Desk does on login (`_role_based_home_page` in
    // ury/ury/controllers/setup_redirect.py), instead of a dead end.
    const roleHome = roleHomePage(roles);
    if (roleHome) {
      window.location.replace(roleHome);
      return null;
    }
    return <NoAccess />;
  }
  return <Navigate to="/pos/dashboard" replace />;
}
