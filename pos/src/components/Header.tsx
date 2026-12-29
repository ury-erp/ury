import { useState, useEffect, useRef } from 'react';
import { t, tUser } from '../i18n';
import { useLocation, useNavigate } from 'react-router-dom';
import {
  Command,
  User,
  ChevronDown,
  Monitor,
  LogOut,
  RefreshCw,
  Lock,
} from 'lucide-react';
import { Button, Input } from '@ury/ui';
import { isCashierOnly } from '../lib/roles';
import { useRootStore } from '../store/root-store';
import { usePOSStore } from '../store/pos-store';
import type { RootState } from '../store/root-store';
import { logout, withReturnContext, DESK_RETURN_STORAGE_KEY, isPrintStatusDisabled } from '@ury/core';
import { showToast } from '@ury/ui';
import { PrinterStatusButton } from './PrinterWatch';
import { POS_MODES, type PosModeId } from '../register/modes';
import { useRegisterMode } from '../register/mode-store';

const Header = () => {
  const [showUserMenu, setShowUserMenu] = useState(false);
  const userMenuRef = useRef<HTMLDivElement>(null);
  const user = useRootStore((state: RootState) => state.user);
  const searchInputRef = useRef<HTMLInputElement>(null);
  const location = useLocation();
  const navigate = useNavigate();
  const { mode, canChange, setMode } = useRegisterMode();
  const { searchQuery, setSearchQuery, setShowVoluntaryClosing, posProfile } = usePOSStore();
  const printStatusDisabled = isPrintStatusDisabled(posProfile);
  const { orderSearchQuery, setOrderSearchQuery } = useRootStore();
  const [orderSearchInput, setOrderSearchInput] = useState(orderSearchQuery);

  // These modes have their own menu search, so the header's would be a second one.
  const modeHasSearch = location.pathname === '/register' && (mode === 'Tiles' || mode === 'Keyboard' || mode === 'Floor');

  // Determine placeholder and handlers based on route
  let searchPlaceholder = t('header.search_placeholder_default');
  let searchValue: string | undefined = undefined;
  let searchOnChange: ((e: React.ChangeEvent<HTMLInputElement>) => void) | undefined = undefined;
  if (location.pathname === '/orders') {
    searchPlaceholder = t('header.search_placeholder_orders');
    searchValue = orderSearchInput;
    searchOnChange = (e) => setOrderSearchInput(e.target.value);
  } else if (location.pathname === '/reservations') {
    searchPlaceholder = t('header.search_placeholder_reservations');
    searchValue = searchQuery;
    searchOnChange = (e) => setSearchQuery(e.target.value);
  } else if (location.pathname === '/register') {
    searchPlaceholder = t('header.search_placeholder_menu');
    searchValue = searchQuery;
    searchOnChange = (e) => setSearchQuery(e.target.value);
  }

  // Debounce order search
  useEffect(() => {
    if (location.pathname !== '/orders') return;
    const handler = setTimeout(() => {
      setOrderSearchQuery(orderSearchInput);
    }, 300);
    return () => clearTimeout(handler);
  }, [orderSearchInput, setOrderSearchQuery, location.pathname]);

  // Keep input in sync with store (if cleared elsewhere)
  useEffect(() => {
    if (location.pathname === '/orders') {
      setOrderSearchInput(orderSearchQuery);
    }
  }, [location.pathname, orderSearchQuery]);

  // Handle clicks outside of menus
  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      if (userMenuRef.current && !userMenuRef.current.contains(event.target as Node)) {
        setShowUserMenu(false);
      }
    };

    document.addEventListener('mousedown', handleClickOutside);
    return () => {
      document.removeEventListener('mousedown', handleClickOutside);
    };
  }, []);

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        // Without a header search, the mode's own field takes the shortcut.
        (searchInputRef.current ?? document.querySelector<HTMLInputElement>(
          '[data-testid="mode-tiles"] input[type="search"], [data-testid="mode-floor"] input[type="search"], '
          + '[data-testid="mode-keyboard"] [role="combobox"]'
        ))?.focus();
      }
    };
    document.addEventListener('keydown', handleKeyDown);
    return () => document.removeEventListener('keydown', handleKeyDown);
  }, []);

  const handleUserMenuToggle = () => {
    setShowUserMenu(!showUserMenu);
  };

  const handleLogout = async () => {
    try {
      await logout();
      window.location.href = '/login?redirect-to=%2Fpos';
    } catch {
      showToast.error(t('errors.failed_logout'));
    }
  };

  const handleClearCache = () => {
    // Clear all local storage
    localStorage.clear();
    // Clear all session storage
    sessionStorage.clear();
    // Reload the page
    window.location.reload();
  };

  const handleModeChange = (next: PosModeId) => {
    setMode(next);
    setShowUserMenu(false);
    if (location.pathname !== '/register') navigate('/register');
  };

  const handleCloseShift = () => {
    setShowUserMenu(false);
    setShowVoluntaryClosing(true);
  };

  return (
    <header className="sticky top-0 z-40 bg-white border-b border-border">
      <div className="flex items-center justify-between h-12 px-4 md:px-6">
        {/* Logo */}
        <div className="flex items-center">
          <a
            href="/desk"
            onClick={() => {
              try {
                sessionStorage.setItem(
                  DESK_RETURN_STORAGE_KEY,
                  JSON.stringify({
                    path: window.location.pathname + window.location.search,
                    label: 'POS',
                  })
                );
              } catch {
                /* ignore */
              }
            }}
            className="flex items-center gap-3"
          >
            <img
              src="/assets/ury/pos/ury_pos.png"
              alt="URY POS"
              className="h-8 w-auto"
            />
          </a>
        </div>

        {/* Search Bar */}
        {location.pathname !== '/dashboard' && !modeHasSearch ? (
          <div className="px-3 py-1 h-7 flex-1 flex items-center max-w-2xl mx-8 bg-gray-50 hover:bg-gray-100 border border-input rounded-md text-sm">
            <Input
              ref={searchInputRef}
              placeholder={searchPlaceholder}
              className="h-fit p-0 w-full bg-transparent border-0 focus:outline-none focus-visible:ring-0 focus-visible:ring-offset-0"
              value={searchValue}
              onChange={searchOnChange}
            />
            <div className="flex items-center gap-2 text-gray-400">
              <Command className="w-4 h-4" />
              <span>K</span>
            </div>
          </div>
        ) : (
          <div className="flex-1" />
        )}

        {/* Right side actions */}
        <div className="flex items-center gap-4">
          {/* Printer status (fail-closed when the watch app is absent) */}
          {!printStatusDisabled && <PrinterStatusButton />}
          {/* User menu */}
          <div className="relative" ref={userMenuRef}>
            <Button
              onClick={handleUserMenuToggle}
              variant="ghost"
              className="flex items-center gap-2 h-7 text-gray-600 hover:text-gray-900"
            >
              <div className="w-6 h-6 bg-primary-500 rounded-full flex items-center justify-center">
                <User className="w-3.5 h-3.5 text-white" />
              </div>
              <span className="text-sm font-medium">{tUser(user?.full_name) || t('header.user_fallback')}</span>
              <ChevronDown className="w-4 h-4" />
            </Button>

            {/* User dropdown */}
            {showUserMenu && (
              <div className="absolute end-0 mt-2 w-56 bg-white rounded-lg shadow-lg border border-border z-50">
                <div className="p-4 border-b border-border">
                  <p className="text-sm font-medium text-gray-900">{tUser(user?.full_name) || t('header.user_fallback')}</p>
                  <p className="text-sm text-gray-500">{user?.name || ''}</p>
                </div>
                {canChange && (
                  <label className="flex items-center justify-between gap-3 px-4 py-2 border-b border-border text-sm text-gray-700">
                    <span>{t('pos_mode.title')}</span>
                    <select
                      value={mode}
                      onChange={(e) => handleModeChange(e.target.value as PosModeId)}
                      className="h-8 rounded-md border border-input bg-white px-2 text-sm"
                    >
                      {POS_MODES.map((m) => (
                        <option key={m.id} value={m.id}>{t(m.labelKey)}</option>
                      ))}
                    </select>
                  </label>
                )}
                <div className="py-2">
                  <Button
                    variant="ghost"
                    className="flex justify-start items-center w-full px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 transition-colors"
                    onClick={handleCloseShift}
                  >
                    <Lock className="w-4 h-4 me-3" />
                    {t('header.close_shift')}
                  </Button>
                  <Button
                    variant="ghost"
                    className="flex justify-start items-center w-full px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 transition-colors"
                    onClick={() => window.location.href = '/ury/dashboard'}
                  >
                    <Monitor className="w-4 h-4 me-3" />
                    {t('header.switch_to_dashboard')}
                  </Button>
                  <Button
                    variant="ghost"
                    className="flex justify-start items-center w-full px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 transition-colors"
                    /* withReturnContext carries a return path so the desk shows
                       a floating "Back to POS" chip (return_to_app.js) --
                       otherwise a cashier who steps into the desk for a
                       not-yet-migrated feature has no obvious way back. */
                    onClick={() => {
                      try {
                        sessionStorage.setItem(DESK_RETURN_STORAGE_KEY, JSON.stringify({
                          path: window.location.pathname + window.location.search,
                          label: 'POS',
                        }));
                      } catch {
                        /* ignore */
                      }
                      // Cashier-only users cannot open the URY workspace; send them to their dashboard.
                      window.location.href = withReturnContext(
                        isCashierOnly(user?.roles) ? '/desk/pos-operations' : '/desk/ury'
                      );
                    }}
                  >
                    <Monitor className="w-4 h-4 me-3" />
                    {t('header.switch_to_desk')}
                  </Button>
                  <Button
                    variant="ghost"
                    className="flex justify-start items-center w-full px-4 py-2 text-sm text-gray-700 hover:bg-gray-100 transition-colors"
                    onClick={handleClearCache}
                  >
                    <RefreshCw className="w-4 h-4 me-3" />
                    {t('header.clear_cache')}
                  </Button>
                  <Button
                    variant="ghost"
                    className="flex justify-start items-center w-full px-4 py-2 text-sm text-red-600 hover:bg-red-50 hover:text-red-700 transition-colors"
                    onClick={handleLogout}
                  >
                    <LogOut className="w-4 h-4 me-3" />
                    {t('header.logout')}
                  </Button>
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    </header>
  );
};

export default Header; 