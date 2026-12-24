import { describe, expect, it } from 'vitest';
import { getErrorMessage } from './errorMessage';

describe('getErrorMessage', () => {
  it('shows the message the server sent', () => {
    const err = { _server_messages: JSON.stringify([JSON.stringify({ message: "You don't have access to Report: Daywise Sales" })]) };
    expect(getErrorMessage(err, 'fallback')).toBe("You don't have access to Report: Daywise Sales");
  });

  it('reads the exception when there is no server message', () => {
    const err = { exception: 'frappe.exceptions.PermissionError: Not permitted' };
    expect(getErrorMessage(err, 'fallback')).toBe('Not permitted');
  });

  it('falls back when the error says nothing', () => {
    expect(getErrorMessage({}, 'fallback')).toBe('fallback');
  });
});
