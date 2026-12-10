import { StateCreator } from 'zustand';
import { getLoggedUser, getUserRoles } from '@ury/core';

export interface User {
  name: string; // This stores the user ID
  roles: string[];
  full_name?: string;
}

export interface AuthState {
  user: User | null;
  isLoading: boolean;
  error: string | null;
}

export interface AuthActions {
  checkAuth: () => Promise<void>;
  setUser: (user: User | null) => void;
  clearAuth: () => void;
}

export type AuthSlice = AuthState & AuthActions;

const initialState: AuthState = {
  user: null,
  isLoading: false,
  error: null,
};

/** Build a login URL that returns the user to the current POS path after authentication. */
export const buildLoginRedirectUrl = (pathname: string, search: string): string => {
  const returnPath = `${pathname}${search}` || '/pos';
  return `/login?redirect-to=${encodeURIComponent(returnPath)}`;
};

/** True when the session user is a real authenticated user, not Guest or missing. */
export const isAuthenticatedUser = (user?: string | null): boolean => Boolean(user && user !== 'Guest');

export const createAuthSlice: StateCreator<AuthSlice> = (set, _get) => ({
  ...initialState,

  checkAuth: async () => {
    try {
      set({ isLoading: true, error: null });
      const response = await getLoggedUser();

      if (!isAuthenticatedUser(response)) {
        // If no user is logged in or the session is Guest, redirect to login
        window.location.href = buildLoginRedirectUrl(window.location.pathname, window.location.search);
        return;
      }

      // Get user roles
      const roles = await getUserRoles(response);

      set({
        user: {
          name: response, // Store the user ID in name field
          full_name: roles.full_name,
          roles: roles.roles,
        },
        isLoading: false,
      });
    } catch (error) {
      set({
        error: (error as Error).message,
        isLoading: false,
        user: null,
      });
      // Redirect to login on error, preserving the current path
      window.location.href = buildLoginRedirectUrl(window.location.pathname, window.location.search);
    }
  },

  setUser: (user) => {
    set({ user });
  },

  clearAuth: () => {
    set(initialState);
  },
}); 