import { messageToPlainText } from '@ury/ui';

/** Frappe/frappe-js-sdk error objects carry the real message inside
 * `_server_messages` (a JSON-encoded array of JSON-encoded {message} objects)
 * or `.exception`, not in `.message` (which is often just "417"/"400"). */
export function getErrorMessage(err: any, fallback: string): string {
  try {
    const serverMessages = err?._server_messages ? JSON.parse(err._server_messages) : null;
    if (serverMessages?.length) {
      const first = JSON.parse(serverMessages[0]);
      if (first?.message) return messageToPlainText(first.message);
    }
  } catch {
    // fall through to other shapes below
  }
  if (typeof err?.exception === 'string') {
    const lastLine = err.exception.trim().split('\n').pop();
    if (lastLine) return lastLine.replace(/^\w+(\.\w+)*Error:\s*/, '');
  }
  return err?.message || fallback;
}
