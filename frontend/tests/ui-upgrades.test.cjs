const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const ts = require('typescript');

function loadTs(relativePath, fetchImpl) {
  const filename = path.join(__dirname, '..', relativePath);
  const output = ts.transpileModule(fs.readFileSync(filename, 'utf8'), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
    fileName: filename,
  }).outputText;
  const loaded = { exports: {} };
  new Function('module', 'exports', 'require', 'fetch', output)(loaded, loaded.exports, require, fetchImpl);
  return loaded.exports;
}

const read = rel => fs.readFileSync(path.join(__dirname, '..', rel), 'utf8');

test('fetchCandidateConfig distinguishes enabled, disabled, and network/502 error', async () => {
  const enabledApi = loadTs('src/lib/candidateAccount.ts', async () => Response.json({ enabled: true }, { status: 200 }));
  assert.equal(await enabledApi.fetchCandidateConfig(), 'enabled');

  const disabledApi = loadTs('src/lib/candidateAccount.ts', async () => Response.json({ enabled: false }, { status: 200 }));
  assert.equal(await disabledApi.fetchCandidateConfig(), 'disabled');

  const badGatewayApi = loadTs('src/lib/candidateAccount.ts', async () => new Response('Bad Gateway', { status: 502 }));
  assert.equal(await badGatewayApi.fetchCandidateConfig(), 'error');

  const networkFailApi = loadTs('src/lib/candidateAccount.ts', async () => { throw new Error('ECONNREFUSED'); });
  assert.equal(await networkFailApi.fetchCandidateConfig(), 'error');
});

test('Header ROUTE_TITLES covers interviews, mail-triage, email-templates, and admin mailbox', () => {
  const header = read('src/components/layout/Header.tsx');
  for (const route of ['/interviews', '/mail-triage', '/email-templates', '/admin/mailbox']) {
    assert.ok(header.includes(`'${route}'`), `Missing ROUTE_TITLES entry for ${route}`);
  }
  assert.match(header, /document\.querySelector\('\[role="dialog"\], \.MuiModal-root:not\(\.MuiModal-hidden\)'\)/);
});

test('Withdraw page uses PublicShell and displays live 64-character counter', () => {
  const withdraw = read('src/app/apply/withdraw/page.tsx');
  assert.match(withdraw, /<PublicShell\b/);
  assert.match(withdraw, /\{0\}\/64 ký tự/);
});

test('CommandPalette ignores IME Enter composition, folds Vietnamese accents, and resets cache on error', () => {
  const cp = read('src/components/layout/CommandPalette.tsx');
  assert.match(cp, /isComposing/);
  assert.match(cp, /foldVietnameseText/);
  assert.match(cp, /fetchedRef\.current = false/);
  assert.match(cp, /setFetchError\(true\)/);
});

test('Applicants ranking scopes selection strictly to visible filteredItems and separates shortlisted IDs', () => {
  const page = read('src/app/positions/[id]/applicants/page.tsx');
  assert.match(page, /const selectedItems = filteredItems\.filter\(i => selectedIds\.has\(i\.application_id\)\)/);
  assert.match(page, /const selectedShortlistedIds = selectedItems\.filter\(i => i\.is_shortlisted\)/);
  assert.match(page, /application_ids:\s*selectedShortlistedIds/);
});

test('Applicant detail tabs include duplicate warning indicator and ARIA tabpanel semantics', () => {
  const detail = read('src/app/positions/[id]/applicants/[applicantId]/page.tsx');
  assert.match(detail, /role="tabpanel"/);
  assert.match(detail, /setActiveTab\('history'\)/);
  assert.match(detail, /application\.has_duplicate_warning/);
});

test('Shortlist queue excludes SUBMITTED scorecards before passing queueIds to ScorecardDialog', () => {
  const shortlist = read('src/app/shortlist/page.tsx');
  assert.match(shortlist, /a\.scorecard_id && a\.scorecard_status !== 'SUBMITTED'/);
  assert.match(shortlist, /aria-labelledby/);
});
