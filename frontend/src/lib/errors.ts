/**
 * Reading an API error for display (plan 6.4).
 *
 * The axios interceptor (lib/api/client.ts) already translates the server's `detail`. It is a string for
 * most errors, an object with a `message` for structured ones (e.g. 409 interview conflicts), and a list
 * for request validation errors (422). Only a string is safe to show as-is.
 */

/** The raw `detail` of an API error, for code that needs a structured payload. */
export function apiErrorDetail(err: unknown): unknown {
  return (err as { response?: { data?: { detail?: unknown } } } | null)?.response?.data?.detail;
}

/** A message to show the user: the server's text when there is one, otherwise `fallback`. */
export function errorMessage(err: unknown, fallback: string): string {
  const detail = apiErrorDetail(err);
  if (typeof detail === 'string' && detail.trim()) return detail;
  if (detail && typeof detail === 'object' && !Array.isArray(detail)) {
    const message = (detail as { message?: unknown }).message;
    if (typeof message === 'string' && message.trim()) return message;
  }
  return fallback;
}
