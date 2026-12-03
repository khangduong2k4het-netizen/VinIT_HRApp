const assert = require('node:assert/strict');
const { test } = require('node:test');
const { loadTs, readSource } = require('./helpers/source.cjs');

const read = readSource;

test('API error interceptor keeps structured detail objects (409 interview conflicts) and only localizes their message', () => {
  const api = read('src/lib/api');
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

test('errorMessage shows the server text, a structured message, or the fallback', () => {
  const { errorMessage, apiErrorDetail } = loadTs('src/lib/errors.ts');
  const err = detail => ({ response: { data: { detail } } });
  assert.equal(errorMessage(err('Vị trí không tồn tại'), 'fallback'), 'Vị trí không tồn tại');
  assert.equal(errorMessage(err({ message: 'Trùng lịch', conflicts: [] }), 'fallback'), 'Trùng lịch');
  // 422 validation errors are a list: never shown raw.
  assert.equal(errorMessage(err([{ loc: ['body'], msg: 'x' }]), 'fallback'), 'fallback');
  assert.equal(errorMessage(err('  '), 'fallback'), 'fallback');
  assert.equal(errorMessage(new Error('network'), 'fallback'), 'fallback');
  assert.equal(errorMessage(null, 'fallback'), 'fallback');
  assert.deepEqual(apiErrorDetail(err({ message: 'm' })), { message: 'm' });
});
