/**
 * Random id a client sends with a new order so the server can reject a repeat
 * of the same send. `crypto.randomUUID` is missing on plain-http sites.
 */
export function createRequestId(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  const random = () => Math.random().toString(36).slice(2, 12);
  return `${Date.now().toString(36)}-${random()}-${random()}`;
}
