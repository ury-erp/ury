import { beforeEach, describe, expect, it, vi } from 'vitest';

const getLoggedUserMock = vi.fn();
const getUserRolesMock = vi.fn();

vi.mock('@ury/core', () => ({
  getLoggedUser: () => getLoggedUserMock(),
  getUserRoles: (user: string) => getUserRolesMock(user),
}));

vi.mock('../../lib/pos-profile-api', () => ({
  getCombinedPosProfile: vi.fn(),
}));

import { useRootStore } from '../root-store';
import { buildLoginRedirectUrl, isAuthenticatedUser } from './auth-slice';

describe('auth-slice', () => {
  let assignMock: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    getLoggedUserMock.mockReset();
    getUserRolesMock.mockReset();
    useRootStore.setState({
      user: null,
      isLoading: false,
      error: null,
    });
    assignMock = vi.fn();
    Object.defineProperty(window, 'location', {
      value: { href: '', pathname: '/pos/register', search: '?branch=B1', assign: assignMock },
      writable: true,
    });
    window.location.href = '';
  });

  describe('checkAuth', () => {
    it('loads user and roles for an authenticated cashier', async () => {
      getLoggedUserMock.mockResolvedValue('cashier@example.com');
      getUserRolesMock.mockResolvedValue({
        roles: ['URY Cashier', 'Desk User'],
        full_name: 'Cashier User',
      });

      await useRootStore.getState().checkAuth();

      const state = useRootStore.getState();
      expect(state.user).toEqual({
        name: 'cashier@example.com',
        roles: ['URY Cashier', 'Desk User'],
        full_name: 'Cashier User',
      });
      expect(state.isLoading).toBe(false);
      expect(state.error).toBeNull();
      expect(window.location.href).toBe('');
    });

    it('treats Guest as unauthenticated and redirects to login preserving the path', async () => {
      getLoggedUserMock.mockResolvedValue('Guest');

      await useRootStore.getState().checkAuth();

      expect(useRootStore.getState().user).toBeNull();
      expect(window.location.href).toBe('/login?redirect-to=%2Fpos%2Fregister%3Fbranch%3DB1');
    });

    it('treats null as unauthenticated and redirects to login preserving the path', async () => {
      getLoggedUserMock.mockResolvedValue(null);

      await useRootStore.getState().checkAuth();

      expect(useRootStore.getState().user).toBeNull();
      expect(window.location.href).toBe('/login?redirect-to=%2Fpos%2Fregister%3Fbranch%3DB1');
    });

    it('redirects to login with current path on role fetch error', async () => {
      getLoggedUserMock.mockResolvedValue('rm@example.com');
      getUserRolesMock.mockRejectedValue(new Error('Session expired'));

      await useRootStore.getState().checkAuth();

      const state = useRootStore.getState();
      expect(state.user).toBeNull();
      expect(state.error).toBe('Session expired');
      expect(window.location.href).toBe('/login?redirect-to=%2Fpos%2Fregister%3Fbranch%3DB1');
    });
  });

  describe('isAuthenticatedUser', () => {
    it.each([
      ['cashier@example.com', true],
      ['Guest', false],
      ['', false],
      [null, false],
      [undefined, false],
    ])('%j -> %s', (input, expected) => {
      expect(isAuthenticatedUser(input as string | null | undefined)).toBe(expected);
    });
  });

  describe('buildLoginRedirectUrl', () => {
    it('encodes the current path and query', () => {
      expect(buildLoginRedirectUrl('/pos/register', '?branch=B1')).toBe(
        '/login?redirect-to=%2Fpos%2Fregister%3Fbranch%3DB1'
      );
    });

    it('falls back to /pos when the path is empty', () => {
      expect(buildLoginRedirectUrl('', '')).toBe('/login?redirect-to=%2Fpos');
    });
  });
});
