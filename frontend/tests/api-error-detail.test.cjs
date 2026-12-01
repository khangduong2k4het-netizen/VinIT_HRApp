const assert = require('node:assert/strict');
const { test } = require('node:test');
const fs = require('node:fs');
const path = require('node:path');

const read = rel => fs.readFileSync(path.join(__dirname, '..', rel), 'utf8');

test('API error interceptor keeps structured detail objects (409 interview conflicts) and only localizes their message', () => {
  const api = read('src/lib/api.ts');
  const start = api.indexOf('interceptors.response.use');
  const block = api.slice(start, api.indexOf("status === 401", start));
  assert.match(block, /typeof detail\.message === 'string'/);
  assert.match(block, /detail\.message = localizeServerMessage\(detail\.message\)/);
  // The whole object must not be replaced by a localized string.
  assert.ok(!/error\.response\.data\.detail = localizeServerMessage\(error\.response\.data\.detail\)/.test(block));
});

test('Interview scheduling reads the conflicts array from the structured 409 detail', () => {
  const panel = read('src/components/candidates/InterviewPanel.tsx');
  assert.match(panel, /Array\.isArray\(detail\.conflicts\)/);
  assert.match(panel, /setConflicts\(detail\.conflicts\)/);
});

test('The server interview-conflict message has an English translation so English users do not see a generic error', () => {
  const en = require('../src/i18n/en.json');
  assert.ok(en['Một hoặc nhiều thành viên hội đồng đang trùng lịch phỏng vấn khác.']);
});
