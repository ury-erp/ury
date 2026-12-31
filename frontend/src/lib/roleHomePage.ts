/**
 * Landing pages outside this SPA for roles without manager or Chef UI access,
 * in the order Desk checks them on login (`_role_based_home_page` in
 * ury/ury/controllers/setup_redirect.py). Keep the two in step.
 */
const ROLE_HOME_PAGES: [role: string, home: string][] = [
  ['URY Cashier', '/pos'],
  ['URY Captain', '/ury/serve'],
];

export function roleHomePage(roles: string[]): string | null {
  return ROLE_HOME_PAGES.find(([role]) => roles.includes(role))?.[1] ?? null;
}
