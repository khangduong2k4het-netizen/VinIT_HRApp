/**
 * Bước xác nhận của công cụ dọn dữ liệu test phải KHÔNG bật nút khi chuỗi xác
 * nhận rỗng.
 *
 * Vì sao có test này: `confirmMatches` so hai chuỗi bằng `===`. Nếu máy chủ trả
 * `confirmation_phrase` rỗng (đổi backend, hoặc server cũ chưa có trường) thì
 * `"" === ""` là khớp, nút "Xoá dữ liệu đã chọn" bật dù ADMIN chưa gõ gì —
 * đúng thứ mà bước xác nhận sinh ra để chặn. Backend vẫn trả 422 nên không xoá
 * được thật, nhưng bắt người dùng bấm rồi mới báo lỗi là thiết kế tồi.
 *
 * Test chạy biểu thức THẬT trong TestDataPurge.tsx (đọc từ source), nên nếu ai
 * đổi điều kiện ở đó thì test này đổi theo hoặc đỏ ngay.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');

const source = fs.readFileSync(path.join(__dirname, '..', 'src', 'app', 'admin', 'TestDataPurge.tsx'), 'utf8');

// Lấy đúng biểu thức gán cho confirmMatches, bỏ comment.
const match = source.match(/const confirmMatches = ([\s\S]*?);\n/);
assert.ok(match, 'Không tìm thấy khai báo confirmMatches trong TestDataPurge.tsx');

const expression = match[1].replace(/\/\/[^\n]*/g, '');
const confirmMatches = (phrase, typed) =>
  new Function('phrase', 'typed', `return (${expression});`)(phrase, typed);

test('chuỗi xác nhận rỗng thì KHÔNG được coi là đã xác nhận', () => {
  assert.equal(confirmMatches('', ''), false, 'rỗng + chưa gõ phải là false');
  assert.equal(confirmMatches('', '   '), false, 'rỗng + toàn khoảng trắng phải là false');
});

test('có chuỗi xác nhận thì so khớp như cũ', () => {
  assert.equal(confirmMatches('OK', ''), false, 'chưa gõ gì phải là false');
  assert.equal(confirmMatches('OK', 'XOA DU LIEU'), false, 'gõ sai phải là false');
  assert.equal(confirmMatches('OK', 'OK'), true, 'gõ đúng phải là true');
  assert.equal(confirmMatches('OK', ' ok '), true, 'khác hoa/thường và có padding vẫn đúng');
});
