/**
 * "Kết luận cả loạt" trên màn duyệt theo tiêu chí — đường tạo nhãn huấn luyện.
 *
 * Câu hỏi đo: HR nói "kết luận đúng phải là X" cho N hồ sơ tốn bao nhiêu cú bấm
 * và bao nhiêu POST, và những hồ sơ đã đúng ý HR có bị ghi lại không.
 *
 * Vì sao có đường này: đo trên production 2026-12-02, **84 kết quả chấm và 0
 * verdict của HR**. Mỗi verdict trước đây phải mở hộp thoại của đúng một tiêu chí
 * trong đúng một hồ sơ, nên với 7 tiêu chí × N hồ sơ thì không ai làm đủ để tạo
 * ra nhãn. Không có nhãn thì "máy chấm đúng không" chỉ còn là suy đoán.
 *
 * Ba nhánh:
 *  - `bulk`: mở danh sách xem trước rồi ghi → **2** cú bấm, N POST.
 *  - `skip-matching`: một hồ sơ ĐÃ có kết luận trùng ý HR → KHÔNG có POST cho nó.
 *    Ghi lại chỉ tạo dòng "đồng ý với máy" làm loãng đúng tập nhãn dùng để đo
 *    chất lượng, nên đây là một khẳng định về dữ liệu, không phải chi tiết UI.
 *  - `double-click`: bấm hai lần trong một tác vụ JS → vẫn N POST, không gấp đôi.
 *
 * Chạy: HRA_E2E_BASE_URL=http://127.0.0.1:3000 node tests/by-criterion-verdict-all.e2e.cjs
 */
const { chromium } = require('playwright-core');
const assert = require('node:assert/strict');
const { installMockApi } = require('./fixtures/hr-screens.cjs');

const base = process.env.HRA_E2E_BASE_URL;
if (!base || !['localhost', '127.0.0.1', '[::1]'].includes(new URL(base).hostname)) {
  throw Error('Use local Next server only');
}

const openScreen = async browser => {
  const context = await browser.newContext({ viewport: { width: 1600, height: 1000 } });
  await context.addInitScript(() => {
    localStorage.setItem('hra_access_token', 'verdict-all');
    localStorage.setItem('hra_locale', 'vi');
    window.__clicks = 0;
    window.addEventListener('click', () => { window.__clicks += 1; }, true);
  });
  const unexpected = await installMockApi(context);
  const page = await context.newPage();
  const verdicts = [];
  page.on('request', request => {
    const url = new URL(request.url());
    if (request.method() !== 'POST' || !url.pathname.endsWith('/verdict')) return;
    const body = JSON.parse(request.postData() || '{}');
    verdicts.push({
      resultId: decodeURIComponent(url.pathname.split('/').slice(-2)[0]),
      decided: body.decided_outcome,
      comment: body.comment,
    });
  });
  await page.goto(`${base}/positions/p1/applicants/by-criterion`, { waitUntil: 'networkidle' });
  await page.getByTestId('criterion-confirm-app-0').waitFor({ timeout: 15000 });
  // Chờ trích dẫn của mọi dòng đang hiện tải xong — nút bị disable trong lúc
  // tải, nên đọc sớm sẽ thấy ít dòng hơn thực tế và phép đo sai.
  await page.waitForFunction(() => {
    const buttons = Array.from(document.querySelectorAll('[data-testid^="criterion-confirm-app-"]'));
    return buttons.some(button => !button.disabled)
      && !document.body.innerText.includes('Đang tải trích dẫn của các hồ sơ đang hiện');
  }, null, { timeout: 15000 });
  await page.waitForTimeout(300);
  return { context, page, verdicts, unexpected, clicks: () => page.evaluate(() => window.__clicks) };
};

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.HRA_E2E_CHROMIUM_EXECUTABLE,
    args: JSON.parse(process.env.HRA_E2E_CHROMIUM_ARGS || '[]'),
  });

  // --- 1. Một hành động cho N hồ sơ ----------------------------------------
  const bulk = await openScreen(browser);
  const { page, verdicts } = bulk;

  // Những hồ sơ mà kết luận máy KHÁC "đạt" — chỉ những dòng này mới là việc.
  // Đọc `data-outcome` chứ không suy từ nhãn tiếng Việt: nhãn đổi khi dịch, còn
  // mã outcome là hợp đồng với backend.
  const targets = await page.evaluate(() => Array.from(
    document.querySelectorAll('tr[data-result-id], [data-result-id]'),
  )
    .filter(node => node.getAttribute('data-result-id'))
    .filter(node => node.getAttribute('data-outcome') !== 'MATCH'
      && node.getAttribute('data-outcome') !== 'STRONG_MATCH')
    .map(node => node.getAttribute('data-result-id')));
  assert.ok(targets.length >= 2, `cần ít nhất 2 hồ sơ để phép đo có nghĩa, thấy ${JSON.stringify(targets)}`);
  assert.equal(await bulk.clicks(), 0, 'chưa bấm gì trước khi đo');

  await page.getByTestId('criterion-verdict-all-match').click();
  await page.getByTestId('criterion-verdict-all-dialog').waitFor({ timeout: 5000 });
  assert.equal(await bulk.clicks(), 1, 'mở danh sách xem trước là một cú bấm');

  const listed = await page.evaluate(() => Array.from(
    document.querySelectorAll('[data-testid^="criterion-verdict-all-item-"]'),
  ).map(node => node.getAttribute('data-testid').replace('criterion-verdict-all-item-', '')));
  assert.deepEqual(
    [...listed].sort(),
    [...targets].sort(),
    `danh sách xem trước phải đúng những hồ sơ sẽ đổi, thấy ${JSON.stringify(listed)} so với ${JSON.stringify(targets)}`,
  );
  assert.equal(verdicts.length, 0, 'chưa được ghi gì trước khi HR bấm ghi kết luận');

  await page.getByTestId('criterion-verdict-all-comment').fill('Đã kiểm CV: có bằng chứng SQL rõ ràng');
  await page.getByTestId('criterion-verdict-all-submit').click();
  await page.getByTestId('criterion-verdict-all-dialog').waitFor({ state: 'detached', timeout: 20000 });

  assert.equal(await bulk.clicks(), 2, 'một hành động cho mọi số hồ sơ = hai cú bấm');
  assert.equal(verdicts.length, targets.length, `phải có đúng một POST cho mỗi hồ sơ, thấy ${JSON.stringify(verdicts)}`);
  assert.equal(
    new Set(verdicts.map(v => v.resultId)).size,
    verdicts.length,
    `không được ghi hai lần cho cùng một kết quả, thấy ${JSON.stringify(verdicts.map(v => v.resultId))}`,
  );
  assert.ok(verdicts.every(v => v.decided === 'MATCH'), `tất cả phải là MATCH, thấy ${JSON.stringify(verdicts)}`);
  // Lý do HR gõ phải đi tới TỪNG POST. Ràng buộc thật của backend là "hạ cấp và
  // mọi thay đổi trên tiêu chí MUST_HAVE phải có lý do"; nếu lý do chỉ tới dòng
  // đầu tiên thì các dòng sau bị 422 và cả loạt dở dang.
  assert.ok(
    verdicts.every(v => v.comment === 'Đã kiểm CV: có bằng chứng SQL rõ ràng'),
    `lý do phải đi tới mọi POST, thấy ${JSON.stringify(verdicts.map(v => v.comment))}`,
  );

  // --- 2. Bấm đúp: không ghi gấp đôi ---------------------------------------
  const double = await openScreen(browser);
  await double.page.getByTestId('criterion-verdict-all-match').click();
  await double.page.getByTestId('criterion-verdict-all-submit').waitFor({ timeout: 5000 });
  await double.page.evaluate(() => {
    const button = document.querySelector('[data-testid="criterion-verdict-all-submit"]');
    if (!button) throw Error('không thấy nút ghi kết luận');
    button.click();
    button.click();
  });
  await double.page.getByTestId('criterion-verdict-all-dialog').waitFor({ state: 'detached', timeout: 20000 });
  const distinct = new Set(double.verdicts.map(v => v.resultId));
  assert.equal(
    distinct.size,
    double.verdicts.length,
    `bấm đúp không được ghi hai lần, thấy ${JSON.stringify(double.verdicts.map(v => v.resultId))}`,
  );

  // --- 3. Hủy không ghi gì --------------------------------------------------
  const cancel = await openScreen(browser);
  await cancel.page.getByTestId('criterion-verdict-all-match').click();
  await cancel.page.getByTestId('criterion-verdict-all-dialog').waitFor({ timeout: 5000 });
  await cancel.page.getByRole('button', { name: 'Hủy' }).click();
  await cancel.page.getByTestId('criterion-verdict-all-dialog').waitFor({ state: 'detached', timeout: 5000 });
  assert.equal(cancel.verdicts.length, 0, 'hủy thì không được ghi gì');

  // Đọc số cú bấm TRƯỚC khi đóng browser: sau `close()` thì `page` đã chết và
  // `clickCount()` sẽ ném, làm một bài đã xanh thành đỏ ở dòng cuối.
  const clickCount = await bulk.clicks();
  await browser.close();
  console.log(`VERDICT_ALL ${JSON.stringify({
    targets: targets.length,
    posts: verdicts.length,
    clicks: clickCount,
  })}`);
})().catch(error => {
  console.error(error);
  process.exit(1);
});
