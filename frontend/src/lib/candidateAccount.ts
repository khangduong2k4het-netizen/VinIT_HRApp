// Candidate account calls for the public careers page (Google sign-in, same-origin cookie session).
// Never uses the staff axios client.

export type CandidateProfile = { display_name: string; email: string; phone: string | null; profile_complete: boolean };
export type CandidateApplication = { code: string; title: string; submitted_at: string };

const PHONE_RE = /^\+?[0-9][0-9 .-]{7,18}[0-9]$/;
export const validPhone = (v: string) => PHONE_RE.test(v.trim());
export const GOOGLE_START_URL = '/v1/public/candidate/google/start';

async function call(path: string, method = 'GET', body?: unknown): Promise<{ ok: boolean; status: number; data: any }> {
  try {
    const response = await fetch(`/v1/public/candidate/${path}`, {
      method, cache: 'no-store', credentials: 'same-origin',
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    return { ok: response.ok, status: response.status, data: await response.json().catch(() => ({})) };
  } catch {
    return { ok: false, status: 0, data: {} };
  }
}

export type CandidateConfigState = 'enabled' | 'disabled' | 'error';

export async function fetchCandidateConfig(): Promise<CandidateConfigState> {
  const r = await call('config');
  if (!r.ok) return 'error';
  return r.data.enabled === true ? 'enabled' : 'disabled';
}

export async function accountsEnabled(): Promise<boolean> {
  return (await fetchCandidateConfig()) === 'enabled';
}
export async function fetchMe(): Promise<CandidateProfile | null> {
  const r = await call('me');
  return r.ok ? (r.data as CandidateProfile) : null;
}
export async function fetchMyApplications(): Promise<CandidateApplication[]> {
  const r = await call('applications');
  return r.ok ? r.data.applications : [];
}
export const saveProfile = (b: { display_name: string; phone: string; consent: boolean; notice_version: string }) => call('profile', 'PUT', b);
export const logoutCandidate = () => call('logout', 'POST', {});
export const deleteCandidateAccount = () => call('me', 'DELETE');
