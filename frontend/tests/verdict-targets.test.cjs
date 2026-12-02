const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const ts = require('typescript');

// Cùng cách nạp với `criterion-action.test.cjs`: biên dịch đúng file thật bằng
// `typescript` rồi chạy. Không chép lại luật vào test — bản chép sẽ trôi khỏi
// bản đang chạy, và test sẽ xanh trên một luật mà sản phẩm không dùng.
function loadTypeScriptModule(relativePath) {
  const filename = path.join(__dirname, '..', relativePath);
  const source = fs.readFileSync(filename, 'utf8');
  const output = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2020 },
    fileName: filename,
  }).outputText;
  const loaded = { exports: {} };
  // eslint-disable-next-line no-new-func
  new Function('module', 'exports', 'require', output)(loaded, loaded.exports, require);
  return loaded.exports;
}

const { pickVerdictTargets } = loadTypeScriptModule('src/lib/verdictTargets.ts');

const rows = [
  { applicationId: 'app-1', candidateName: 'Trần Văn A' },
  { applicationId: 'app-2', candidateName: 'Lê Thị B' },
  { applicationId: 'app-3', candidateName: 'Phạm Văn C' },
];

test('bỏ qua dòng không có result_id', () => {
  const map = { 'app-1': { result_id: 'r1', outcome: 'NO_MATCH' }, 'app-2': {}, 'app-3': null };
  const targets = pickVerdictTargets(rows, id => map[id], 'MATCH');
  assert.deepStrictEqual(targets.map(t => t.resultId), ['r1']);
});

test('bỏ qua dòng đã đúng ý HR — không làm loãng nhãn đo chất lượng', () => {
  const map = {
    'app-1': { result_id: 'r1', outcome: 'NO_MATCH' },
    'app-2': { result_id: 'r2', outcome: 'MATCH' },
    'app-3': { result_id: 'r3', outcome: 'UNCLEAR' },
  };
  const targets = pickVerdictTargets(rows, id => map[id], 'NO_MATCH');
  // app-1 đã là NO_MATCH; app-2 MATCH khác ý; app-3 UNCLEAR khác ý.
  assert.deepStrictEqual(targets.map(t => t.applicationId), ['app-2', 'app-3']);
});

test('STRONG_MATCH vẫn là mục tiêu khi HR chọn MATCH', () => {
  // Chỉ so sánh bằng đúng giá trị: STRONG_MATCH vẫn là một lần hạ cấp thật khi
  // HR ghi MATCH, nên nó phải xuất hiện để backend đòi lý do.
  const map = { 'app-1': { result_id: 'r1', outcome: 'STRONG_MATCH' } };
  const targets = pickVerdictTargets(rows.slice(0, 1), id => map[id], 'MATCH');
  assert.deepStrictEqual(targets.map(t => t.resultId), ['r1']);
});

test('không trả về cùng một result_id hai lần', () => {
  const map = { 'app-1': { result_id: 'dup', outcome: 'NO_MATCH' }, 'app-2': { result_id: 'dup', outcome: 'NO_MATCH' } };
  const targets = pickVerdictTargets(rows.slice(0, 2), id => map[id], 'MATCH');
  assert.deepStrictEqual(targets.map(t => t.resultId), ['dup']);
  assert.equal(targets.length, 1, 'hai lần ghi cùng một dòng làm tiến độ báo sai');
});

test('không có mục tiêu nào thì trả về rỗng, không ném lỗi', () => {
  assert.deepStrictEqual(pickVerdictTargets(rows, () => undefined, 'MATCH'), []);
  assert.deepStrictEqual(pickVerdictTargets([], () => ({ result_id: 'r1', outcome: 'NO_MATCH' }), 'MATCH'), []);
});

test('giữ nguyên thứ tự hiển thị và tên để hiện trong hộp thoại', () => {
  const map = { 'app-1': { result_id: 'r1', outcome: 'NO_MATCH' }, 'app-2': { result_id: 'r2', outcome: 'NO_MATCH' } };
  const targets = pickVerdictTargets(rows.slice(0, 2), id => map[id], 'MATCH');
  assert.deepStrictEqual(targets.map(t => t.name), ['Trần Văn A', 'Lê Thị B']);
});
