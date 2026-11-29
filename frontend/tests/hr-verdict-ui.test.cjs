/**
 * Hợp đồng của đường "HR nâng/hạ cấp" và cách hiển thị điểm.
 *
 * Đây là test đọc mã nguồn, cùng kiểu với các test giao diện khác trong thư
 * mục này: chúng bảo vệ những quyết định mà một bản refactor vô tình có thể
 * đảo ngược, chứ không kiểm tra React render (repo không có hạ tầng DOM).
 *
 * Ba thứ được bảo vệ:
 *   1. `null` không bao giờ hiện thành `0%`.
 *   2. Nút nâng/hạ cấp hiện cho MỌI tiêu chí HR có quyền, không chỉ tiêu chí
 *      bị gắn cờ — nếu chỉ hiện cho tiêu chí bị gắn cờ thì không có cách nào
 *      sửa một kết luận quá tay, và cũng không có dữ liệu hiệu chuẩn.
 *   3. Hạ cấp phải kèm lý do, ở cả giao diện lẫn API.
 */
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');

const root = path.join(__dirname, '..');
const read = rel => fs.readFileSync(path.join(root, rel), 'utf8');

/** Bỏ comment trước khi khẳng định: một câu giải thích không phải mã chạy. */
const stripComments = source => source
  .replace(/\/\*[\s\S]*?\*\//g, '')
  .replace(/(^|[^:])\/\/.*$/gm, '$1');

test('a null score is a state, never a zero', () => {
  const source = read('src/lib/scoreDisplay.ts');
  assert.match(source, /if \(score === null \|\| score === undefined\) \{/);
  // Điểm 0 là kết luận thật ("đã đối chiếu, không đạt") nên phải đi qua.
  assert.match(source, /return `\$\{score\}%`/);
});

test('the evidence card does not print a score for an unscored criterion', () => {
  const source = stripComments(read('src/components/candidates/EvidenceCard.tsx'));
  assert.match(source, /isCriterionUnscored\(result\.score\)/, 'card phải phân biệt chưa chấm với 0%');
  assert.match(source, /criterionScoreLabel\(result\.score, result\.outcome\)/);
});

test('the applicant list says "chưa chấm" instead of a dash or a zero', () => {
  const source = stripComments(read('src/app/positions/[id]/applicants/page.tsx'));
  assert.match(source, /overallScoreLabel\(item\.matching_score\)/);
  assert.match(source, /Chưa chấm/);
});

test('the verdict action is available on every criterion, not only flagged ones', () => {
  const source = stripComments(read('src/components/candidates/EvidenceCard.tsx'));
  // Khối nút phải nằm ngoài điều kiện `result.requires_verification`.
  const reviewBlockEnd = source.indexOf('criterion-verdict-block');
  const verdictBlock = source.slice(source.lastIndexOf('{canReview && onVerdict', reviewBlockEnd), reviewBlockEnd);
  assert.ok(verdictBlock.includes('canReview && onVerdict'), 'khối verdict chỉ phụ thuộc quyền, không phụ thuộc cờ');
  assert.ok(!verdictBlock.includes('requires_verification &&'), 'không được lồng verdict vào điều kiện gắn cờ');
});

test('a downgrade cannot be saved without a reason', () => {
  const source = stripComments(read('src/components/candidates/CriterionVerdictDialog.tsx'));
  assert.match(source, /const mustExplain = isDowngrade \|\| \(isUpgrade && isMandatory\)/);
  assert.match(source, /const canSubmit = !saving && \(!mustExplain \|\| comment\.trim\(\)\.length > 0\)/);
});

test('the API rejects a downgrade without a reason, so the rule does not live only in the browser', () => {
  const source = stripComments(read('../backend/app/api/assessments.py'));
  assert.match(source, /Cần nêu lý do khi hạ cấp kết luận của một tiêu chí/);
  assert.match(source, /Cần nêu lý do khi đổi kết luận của tiêu chí bắt buộc/);
});

test('saving a verdict updates the header score from the same response', () => {
  const source = stripComments(read('src/app/positions/[id]/applicants/[applicantId]/page.tsx'));
  assert.match(source, /submitCriterionVerdict/);
  // Điểm, coverage, trạng thái đến từ response của chính lần lưu.
  assert.match(source, /matching_score: verdict\.matching_score/);
  assert.match(source, /evidence_coverage: verdict\.evidence_coverage/);
  assert.match(source, /outcome: verdict\.decided_outcome/);
});

test('a page number cannot be sent without the quote it points into', () => {
  const source = stripComments(read('src/components/candidates/CriterionVerdictDialog.tsx'));
  // Ràng buộc của migration 00042 từ chối cặp (trang, không trích dẫn) bằng
  // IntegrityError — tức 500. Giao diện không được phép gửi cặp đó, và API phải
  // trả một câu thay vì để ràng buộc nổ.
  assert.match(source, /disabled=\{!quote\.trim\(\)\}/);
  assert.match(source, /evidencePage: quote\.trim\(\) && page \? Number\(page\) : undefined/);
  const api = stripComments(read('../backend/app/api/assessments.py'));
  assert.match(api, /VERDICT_PAGE_NEEDS_QUOTE/);
  assert.match(api, /Số trang chỉ có nghĩa khi có trích dẫn/);
});

test('the machine verdict is shown in words, not as a raw enum', () => {
  const source = stripComments(read('src/components/candidates/CriterionVerdictDialog.tsx'));
  // "Máy kết luận: STRONG_MATCH" là chuỗi tiếng Anh trong giao diện tiếng Việt.
  assert.match(source, /shortLabels\[machineOutcome\]/);
  assert.doesNotMatch(source, /<strong>\{machineOutcome\}<\/strong>/);
});

test('the displayed score after a save uses the backend score map', () => {
  const source = stripComments(read('src/app/positions/[id]/applicants/[applicantId]/page.tsx'));
  assert.match(source, /outcome === 'STRONG_MATCH'\) return 100/);
  assert.match(source, /outcome === 'MATCH'\) return 80/);
  assert.match(source, /outcome === 'NO_MATCH'\) return 0/);
});

test('an unreadable CV is reported as a document problem, not a missing skill', () => {
  const source = read('src/lib/scoreDisplay.ts');
  assert.match(source, /CV không đọc được nội dung/);
  assert.match(source, /xin lại bản có lớp văn bản|cần ứng viên gửi lại/);
});

test('the backend distinguishes CV_UNREADABLE from NEEDS_HR_VERIFICATION', () => {
  const schema = stripComments(read('../backend/app/schemas/applications.py'));
  assert.match(schema, /CV_UNREADABLE = "CV_UNREADABLE"/);
  const workspace = stripComments(read('../backend/app/services/workspace.py'));
  assert.match(workspace, /if matching_status == "CV_UNREADABLE":\s*\n\s*return False/,
    'CV không đọc được không phải việc "xác minh bằng chứng"');
});

test('an unreadable CV does not abort the whole assessment run', () => {
  const source = stripComments(read('../backend/app/workers/processor.py'));
  assert.match(source, /CV_UNREADABLE/);
  // Raise sẽ biến một hồ sơ hỏng thành lỗi của cả chiến dịch.
  assert.ok(!/raise RuntimeError\(\s*f"EXTRACTION_UNUSABLE/.test(source),
    'extraction failure must not raise: it would fail every other application in the run');
});

test('HR verdicts survive a re-assessment instead of being overwritten', () => {
  const source = stripComments(read('../backend/app/workers/processor.py'));
  assert.match(source, /apply_hr_verdicts\(\s*criteria_items, validated,/);
  assert.match(source, /_human_decided_criterion_ids/);
});

test('the calibration queue reuses the backend flag instead of re-deriving it', () => {
  const source = stripComments(read('src/lib/applicantReview.ts'));
  assert.match(source, /case 'CALIBRATION':[\s\S]*?is_calibration_candidate/,
    'luật chọn mẫu phải là một, không phải hai bản gần giống nhau');
  // Và backend phải thật sự tính cờ đó trên mỗi dòng xếp hạng.
  const api = stripComments(read('../backend/app/api/assessments.py'));
  assert.match(api, /item\["is_calibration_candidate"\] = calibration_candidate\(item\)/);
});

test('the calibration queue is not presented as outstanding work', () => {
  const source = stripComments(read('src/lib/workVocabulary.ts'));
  // Nếu xếp vào ACTION, nó sẽ chen lên đầu danh sách việc thật — nhưng không
  // hồ sơ nào bị chặn nếu bỏ qua nó.
  assert.match(source, /CALIBRATION: 'DECISION'/);
});

test('HR verdict history is auditable back to the person who changed it', () => {
  const api = stripComments(read('../backend/app/api/assessments.py'));
  assert.match(api, /HR_CRITERION_VERDICT/);
  assert.match(api, /\/results\/{result_id}\/verdicts/);
});

test('the ML export never ships CV text', () => {
  const api = stripComments(read('../backend/app/api/assessments.py'));
  const start = api.indexOf('async def export_criterion_verdicts');
  const body = api.slice(start, start + 4000);
  assert.ok(!/cv_text|extracted_text/.test(body),
    'nhãn là thứ cần cho huấn luyện; văn bản CV là dữ liệu cá nhân, không đi qua endpoint danh sách');
  assert.match(body, /machine_label/);
  assert.match(body, /human_label/);
});
