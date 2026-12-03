// Public application portal helpers. This module deliberately does not use the
// authenticated axios client: candidates have no account, and a signed-in HR
// user's token must never be attached to a candidate submission.

export const ALLOWED_EXTENSIONS = ['.pdf', '.docx', '.jpg', '.jpeg', '.png'];
// Mirrors the backend default MAX_FILE_SIZE_BYTES; the server remains the authority.
export const MAX_FILE_BYTES = 10_000_000;
// Version of the consent wording rendered by ApplyPage. Deploy wording and
// backend PUBLIC_INTAKE_NOTICE_VERSION together; never infer it from the server.
export const CONSENT_NOTICE_VERSION = 'v4';

export type PublicPosition = {
  code: string; title: string; unit?: string | null; location?: string | null; employment_type?: string | null;
  level?: string | null; work_mode?: string | null; opened_at?: string | null; headcount?: number | null;
};
export type PublicPositionDetail = PublicPosition & {
  level?: string | null;
  work_mode?: string | null;
  posting_content?: string | null;
  jd?: string | null;
  jd_language?: string | null;
};

export type ApplyFailure = 'RATE_LIMIT' | 'UNAVAILABLE' | 'POSITION_CLOSED' | 'CONSENT' | 'NOTICE_CHANGED' | 'FILE' | 'NETWORK';

export function validateCv(file: File | null): 'MISSING' | 'TYPE' | 'SIZE' | null {
  if (!file) return 'MISSING';
  const name = file.name.toLowerCase();
  if (!ALLOWED_EXTENSIONS.some(ext => name.endsWith(ext))) return 'TYPE';
  if (file.size === 0 || file.size > MAX_FILE_BYTES) return 'SIZE';
  return null;
}

export function failureFromStatus(status: number): ApplyFailure {
  if (status === 429) return 'RATE_LIMIT';
  if (status === 503) return 'UNAVAILABLE';
  if (status === 404) return 'POSITION_CLOSED';
  if (status === 409) return 'NOTICE_CHANGED';
  if (status === 413 || status === 400) return 'FILE';
  return 'NETWORK';
}

export function buildWithdrawalReceiptText(positionCode: string, positionTitle: string, token: string, origin: string): string {
  const base = origin.replace(/\/$/, '');
  return [
    'VinUniversity - Application Receipt & Talent Pool Withdrawal Code',
    `Position: ${positionTitle} (${positionCode})`,
    '',
    'One-time Talent Pool withdrawal code (keep this private; shown once only):',
    token,
    '',
    `Withdraw reuse consent at: ${base}/apply/withdraw`,
  ].join('\n');
}

export type PositionFilters = { query?: string; unit?: string; workMode?: string; level?: string; employmentType?: string };

export function filterPublicPositions(positions: PublicPosition[], opts: PositionFilters): PublicPosition[] {
  const q = (opts.query || '').trim().toLowerCase();
  const unit = (opts.unit || '').trim();
  const workMode = (opts.workMode || '').trim();
  const level = (opts.level || '').trim();
  const employmentType = (opts.employmentType || '').trim();
  return positions.filter(p => {
    if (unit && (p.unit || '') !== unit) return false;
    if (workMode && (p.work_mode || '') !== workMode) return false;
    if (level && (p.level || '') !== level) return false;
    if (employmentType && (p.employment_type || '') !== employmentType) return false;
    if (q) {
      const hay = `${p.title} ${p.code} ${p.unit || ''} ${p.location || ''} ${p.employment_type || ''} ${p.level || ''} ${p.work_mode || ''}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
}

/** Distinct non-empty values of one field with how many positions carry each, most frequent first. */
export function facetCounts(positions: PublicPosition[], key: 'unit' | 'work_mode' | 'level' | 'employment_type'): { value: string; count: number }[] {
  const counts = new Map<string, number>();
  for (const p of positions) {
    const value = (p[key] || '').trim();
    if (value) counts.set(value, (counts.get(value) || 0) + 1);
  }
  return Array.from(counts, ([value, count]) => ({ value, count })).sort((a, b) => b.count - a.count || a.value.localeCompare(b.value));
}

export type JdBlock = { type: 'heading'; text: string } | { type: 'bullets'; items: string[] } | { type: 'paragraph'; text: string };

const BULLET = /^\s*(?:[-*\u2022\u2013]|\d{1,2}[.)])\s+(.*\S)\s*$/;

/** Split plain job-description text into headings, bullet lists and paragraphs so it can be scanned. Text only, no HTML. */
export function parseJdBlocks(raw: string | null | undefined): JdBlock[] {
  const blocks: JdBlock[] = [];
  let bullets: string[] = [];
  let paragraph: string[] = [];
  const flushBullets = () => { if (bullets.length) blocks.push({ type: 'bullets', items: bullets }); bullets = []; };
  const flushParagraph = () => { if (paragraph.length) blocks.push({ type: 'paragraph', text: paragraph.join(' ') }); paragraph = []; };
  for (const line of (raw || '').replace(/\r\n?/g, '\n').split('\n')) {
    const trimmed = line.trim();
    if (!trimmed) { flushBullets(); flushParagraph(); continue; }
    const bullet = BULLET.exec(line);
    if (bullet) { flushParagraph(); bullets.push(bullet[1]); continue; }
    const isHeading = /^#{1,3}\s+\S/.test(trimmed)
      || (trimmed.length <= 80 && trimmed.endsWith(':'))
      || (trimmed.length <= 60 && trimmed.length > 3 && trimmed === trimmed.toUpperCase() && /[A-ZÀ-Ỹ]/.test(trimmed));
    if (isHeading) { flushBullets(); flushParagraph(); blocks.push({ type: 'heading', text: trimmed.replace(/^#{1,3}\s+/, '').replace(/:$/, '') }); continue; }
    flushBullets();
    paragraph.push(trimmed);
  }
  flushBullets(); flushParagraph();
  return blocks;
}

export function formatPostedDate(iso: string | null | undefined): string {
  if (!iso) return '';
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? '' : date.toLocaleDateString('vi-VN', { day: '2-digit', month: '2-digit', year: 'numeric' });
}

export function positionShareUrl(origin: string, code: string): string {
  return `${origin.replace(/\/$/, '')}/apply?code=${encodeURIComponent(code)}`;
}

export async function fetchPublicPositions(): Promise<PublicPosition[]> {
  const response = await fetch('/v1/public/positions', { cache: 'no-store' });
  if (!response.ok) throw new Error(String(response.status));
  return (await response.json()).positions as PublicPosition[];
}

export async function fetchPublicPositionDetail(code: string): Promise<PublicPositionDetail | null> {
  const response = await fetch(`/v1/public/positions/${encodeURIComponent(code)}`, { cache: 'no-store' });
  if (!response.ok) return null;
  return (await response.json()) as PublicPositionDetail;
}

export async function submitApplication(code: string, file: File, consentProcessing: boolean, honeypot: string): Promise<{ ok: true; withdrawalToken?: string } | { ok: false; failure: ApplyFailure }> {
  if (!consentProcessing) return { ok: false, failure: 'CONSENT' };
  const body = new FormData();
  body.append('file', file);
  body.append('consent_processing', 'true');
  body.append('notice_version', CONSENT_NOTICE_VERSION);
  body.append('website', honeypot);
  try {
    const response = await fetch(`/v1/public/positions/${encodeURIComponent(code)}/apply`, { method: 'POST', body, credentials: 'same-origin' });
    if (response.ok) {
      const data = await response.json();
      if (data.status !== 'received' || !/^[0-9a-f]{64}$/.test(data.withdrawal_token ?? '')) {
        return { ok: false, failure: 'NETWORK' };
      }
      return { ok: true, withdrawalToken: data.withdrawal_token };
    }
    return { ok: false, failure: failureFromStatus(response.status) };
  } catch {
    return { ok: false, failure: 'NETWORK' };
  }
}

export async function withdrawTalentPool(token: string): Promise<boolean> {
  try {
    const response = await fetch('/v1/public/talent-pool/withdraw', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ token: token.trim().toLowerCase() }),
    });
    return response.ok;
  } catch {
    return false;
  }
}
