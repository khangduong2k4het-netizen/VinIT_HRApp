const assert = require('node:assert/strict');
const { test } = require('node:test');
const fs = require('node:fs');
const path = require('node:path');

const read = rel => fs.readFileSync(path.join(__dirname, '..', rel), 'utf8');
const en = require('../src/i18n/en.json');

test('Interview panel lists evidence-based questions grouped by criterion with kind, evidence and a copy-all button', () => {
  const panel = read('src/components/candidates/InterviewPanel.tsx');
  assert.match(panel, /groupQuestions\(brief\.questions\)/);
  assert.match(panel, /QUESTION_KIND\[q\.kind\]/);
  assert.match(panel, /q\.evidence_quote/);
  assert.match(panel, /q\.listen_for/);
  assert.match(panel, /navigator\.clipboard\.writeText/);
  assert.match(panel, /Sao chép tất cả câu hỏi/);
});

test('Every label of the question list has an English translation', () => {
  for (const key of [
    'Câu hỏi gợi ý theo bằng chứng trong CV', 'Sao chép tất cả câu hỏi', 'Đã sao chép', 'Bằng chứng', 'Nên lắng nghe',
    'Xác minh', 'Đào sâu', 'Lấp khoảng trống', 'HR đã xác nhận', 'HR đã báo sai bằng chứng', 'Bắt buộc', 'Ưu tiên', 'Trang {0}',
  ]) assert.ok(en[key], key);
});
