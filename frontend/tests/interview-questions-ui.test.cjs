const assert = require('node:assert/strict');
const { test } = require('node:test');
const fs = require('node:fs');
const path = require('node:path');

const read = rel => fs.readFileSync(path.join(__dirname, '..', rel), 'utf8');
const en = require('../src/i18n/en.json');

test('Interview panel lists evidence-based questions grouped by criterion with kind, evidence and what to listen for', () => {
  const panel = read('src/components/candidates/InterviewPanel.tsx');
  assert.match(panel, /groupQuestions\(brief\.questions\)/);
  assert.match(panel, /QUESTION_KIND\[q\.kind\]/);
  assert.match(panel, /q\.evidence_quote/);
  assert.match(panel, /q\.listen_for/);
  // Copying moved into the per-session question sheet; the old loose copy-all button is gone.
  assert.ok(!/copyQuestions/.test(panel));
});

test('Each session shows an editable question sheet only to people allowed to view it', () => {
  const panel = read('src/components/candidates/InterviewPanel.tsx');
  assert.match(panel, /session\.can_view_question_notes && \(/);
  assert.match(panel, /<InterviewQuestionSheet/);
  assert.match(panel, /canEdit=\{session\.can_manage\}/);
  const sheet = read('src/components/candidates/InterviewQuestionSheet.tsx');
  assert.match(sheet, /saveQuestionNotes\(sessionId, draft\)/);
  assert.match(sheet, /buildQuestionSheetText\(questions, t\)/);
  assert.match(sheet, /navigator\.clipboard\.writeText\(draft\)/);
  assert.match(sheet, /QUESTION_NOTES_MAX = 8000/);
  assert.match(sheet, /Dành cho người phỏng vấn, không gửi cho ứng viên\./);
  assert.match(sheet, /readOnly: !canEdit/);
  // The Save button explains itself: a status chip and a tooltip when there is nothing to save.
  assert.match(sheet, /disabled=\{!dirty \|\| busy\}/);
  assert.match(sheet, /Chưa lưu/);
  assert.match(sheet, /Chưa có thay đổi để lưu/);
  // Replacing existing text is confirmed inside the page; window.confirm can be suppressed and leave Save grey.
  assert.ok(!/window\.confirm/.test(sheet));
  assert.match(sheet, /setConfirmFill\(true\)/);
  assert.match(read('src/lib/api.ts'), /question-notes/);
});

test('Every label of the question list and the question sheet has an English translation', () => {
  for (const key of [
    'Câu hỏi gợi ý theo bằng chứng trong CV', 'Đã sao chép', 'Bằng chứng', 'Nên lắng nghe',
    'Xác minh', 'Đào sâu', 'Lấp khoảng trống', 'HR đã xác nhận', 'HR đã báo sai bằng chứng', 'Bắt buộc', 'Ưu tiên', 'Trang {0}',
    'Phiếu câu hỏi phỏng vấn', 'Điền từ gợi ý', 'Câu hỏi của tôi', 'Lưu phiếu', 'Sao chép phiếu', 'Đã lưu phiếu câu hỏi.',
    'Không thể lưu phiếu câu hỏi.', 'Dành cho người phỏng vấn, không gửi cho ứng viên.', 'Bạn chỉ có quyền xem phiếu này.',
    'Phiếu đang có nội dung. Điền từ gợi ý sẽ thay thế toàn bộ nội dung đang soạn. Tiếp tục?',
    'Soạn các câu hỏi bạn muốn hỏi ứng viên…', '{0}/{1} ký tự', 'Thay thế', 'Giữ nội dung hiện tại', 'Nội dung điền từ gợi ý trùng với bản đã lưu, nên không có gì cần lưu.', 'Chưa lưu', 'Đã lưu', 'Phiếu trống', 'Chưa có thay đổi để lưu', 'Nút Lưu sáng lên khi bạn sửa nội dung.', 'Không thể sao chép. Hãy bôi đen và sao chép thủ công.',
  ]) assert.ok(en[key], key);
});

test('Editing a schedule clears blank prep notes and only resends the panel when it changed, keeping roles', () => {
  const panel = read('src/components/candidates/InterviewPanel.tsx');
  const edit = panel.slice(panel.indexOf('if (editingSession) {'), panel.indexOf('savedSession = res.data;'));
  assert.match(edit, /prep_notes: prepNotes\.trim\(\),/);
  assert.ok(!/prep_notes: prepNotes\.trim\(\) \|\| null/.test(edit));
  assert.match(edit, /panelChanged/);
  assert.match(edit, /\.\.\.\(panelChanged \? \{ panelists: editedPanel \} : \{\}\)/);
  assert.match(edit, /originalPanel\.find\(p => p\.user_id === uid\)\?\.panel_role/);
});
