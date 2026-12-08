import { db, auth, call } from './client';

type LoggedUserResponse = string | null;

interface UserDoc {
  name: string;
  full_name: string;
}

export const getLoggedUser = async (): Promise<LoggedUserResponse> => {
  try {
    const response = await auth.getLoggedInUser();
    return response as LoggedUserResponse;
  } catch (error) {
    console.error('Error getting logged user:', error);
    return null;
  }
};

export const getUserRoles = async (email: string): Promise<{ roles: string[]; full_name: string }> => {
  try {
    // Prefer frappe.boot session data: it reflects the user's *effective* roles
    // (including roles granted outside the User doctype's persisted "Has Role"
    // child table, e.g. Administrator). A fresh db.getDoc('User', email) call
    // reads that child table directly, which is not guaranteed to be populated
    // the same way the session boot's role list is.
    // @ts-ignore - frappe boot shape isn't typed here
    const boot = (window as any)?.frappe?.boot;
    const bootRoles: string[] = boot?.user?.roles || boot?.user_roles || [];
    const bootFullName: string = boot?.user?.full_name || boot?.user_info?.[email]?.fullname || '';

    let roles: string[] = bootRoles;
    let full_name: string = bootFullName;

    // Fallback when boot data is missing (e.g. frappe.boot not loaded yet).
    // Every caller passes the session user. `roles` is a permlevel-1 field on
    // User that restaurant roles cannot read, so roles come from a whitelisted
    // method that returns the session user's own roles; full_name is level 0.
    if (!roles.length) {
      const res = await call.get('ury.ury.api.session_user.get_session_user_access');
      roles = res?.message?.roles || [];
    }
    if (!full_name) {
      const userDoc = await db.getDoc<UserDoc>('User', email);
      full_name = userDoc?.full_name || '';
    }

    return { roles, full_name };
  } catch (error) {
    console.error('Error getting user details:', error);
    return { roles: [], full_name: '' };
  }
};

export const login = async (username: string, password: string): Promise<void> => {
  await auth.loginWithUsernamePassword({ username, password });
};

export const logout = async () => {
  try {
    return auth.logout();
  }catch(e){
    console.error('Error logging out:', e);
    return false;
  }
}

