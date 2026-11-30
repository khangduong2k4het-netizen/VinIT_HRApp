const { chromium } = require('playwright-core');
const assert = require('node:assert/strict');

const base = process.env.HRA_E2E_BASE_URL;
if (!base || !['localhost', '127.0.0.1', '[::1]'].includes(new URL(base).hostname)) {
  throw Error('Use a local disposable Next.js server.');
}
const json = (r, body, status = 200) => r.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) });

// Cho phép ca kiểm "máy chủ trả chuỗi rỗng" dùng lại cùng kịch bản mock.
const PHRASE = process.env.HRA_E2E_PHRASE ?? 'XOA DU LIEU TEST';

const SCOPES = [
  { code: 'CV', label: 'Hồ sơ ứng viên và CV', description: 'Toàn bộ hồ sơ ứng tuyển và tài liệu CV.', pulls_in: [] },
  { code: 'JD', label: 'JD và rubric', description: 'JD và phiên bản tiêu chí.', pulls_in: ['POSITIONS'] },
  { code: 'POSITIONS', label: 'Vị trí tuyển dụng', description: 'Vị trí và phân công.', pulls_in: ['JD'] },
  { code: 'OPERATIONS', label: 'Vận hành và kiểm toán', description: 'Operation và log kiểm toán.', pulls_in: [] },
];

const PREVIEW = {
  requested_scopes: ['JD'],
  effective_scopes: ['JD', 'POSITIONS'],
  implied_scopes: ['POSITIONS'],
  // Câu do máy chủ soạn (services/test_data_purge.py::_scope_note), không phải UI.
  scope_note: 'Phạm vi được mở rộng sang: Vị trí tuyển dụng. Bắt buộc vì hồ sơ ứng viên, '
    + 'chấm điểm, xếp hạng và shortlist đều tham chiếu tới vị trí — xoá vị trí mà giữ chúng sẽ '
    + 'bị khoá ngoại chặn. Nói cách khác: muốn xoá vị trí thì phải xoá cả dữ liệu CV đi kèm.',
  tables: [
    { name: 'positions', rows: 6 },
    { name: 'jd_versions', rows: 8 },
    { name: 'criteria_versions', rows: 9 },
  ],
  total_rows: 23,
  storage: { buckets: [], objects: 0, note: '' },
  protected: [{ table: 'user_profiles', rows: 5 }, { table: 'departments', rows: 2 }],
};

// Trang /admin nạp 10 route cấu hình AI trước khi render Tabs. Thiếu `config` ở
// /admin/ai/active-config là cả cụm Tabs (kể cả tab "Dọn dữ liệu test") không render,
// nên mock phải trả đúng shape thật chứ không phải `{}`.
const ACTIVE_LLM = {
  source: 'environment',
  config_id: null,
  provider: 'local',
  provider_name: null,
  model_name: 'qwen2.5-7b-instruct',
  api_base: 'http://127.0.0.1:8080/v1',
  temperature_default: 0.1,
  input_price_per_million_usd: null,
  output_price_per_million_usd: null,
  api_key_configured: false,
  api_key_hint: null,
  fallbacks: [],
  external_api_allowed: false,
};

const AI_OPTIONS = {
  models: ['qwen2.5-7b-instruct'],
  endpoints: ['http://127.0.0.1:8080/v1'],
  external_api_allowed: false,
  custom_openai_compatible: { api_key_encryption_configured: false },
};

const WORKER_HEALTH = {
  pending: 0, processing: 0, stale_heartbeat: 0, long_running: 0,
  failed_24h: 0, recoveries_24h: 0, oldest_pending_seconds: 0,
  stale_after_seconds: 120, long_running_after_seconds: 1800,
};

const LLM_USAGE = {
  attempts: 0, priced_attempts: 0, unpriced_attempts: 0, estimated_usd: null,
  first_observed_at: null, last_observed_at: null, by_config: [],
};

// Dọn dữ liệu test: ba chốt an toàn phải giữ được, kể cả khi người dùng cố bấm.
(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.HRA_E2E_CHROMIUM_EXECUTABLE,
    args: JSON.parse(process.env.HRA_E2E_CHROMIUM_ARGS || '[]'),
  });
  const c = await browser.newContext({ viewport: { width: 1280, height: 1000 } });
  await c.addInitScript(() => { localStorage.setItem('hra_access_token', 'test'); localStorage.setItem('hra_locale', 'vi'); });

  const calls = { preview: 0, execute: [] };
  await c.route('**/v1/**', async r => {
    const p = new URL(r.request().url()).pathname;
    const method = r.request().method();
    if (p === '/v1/auth/me') return json(r, { user_id: 'admin', display_name: 'Admin', system_roles: ['ADMIN'], position_assignments: [] });
    if (p === '/v1/admin/test-data/scopes') return json(r, { scopes: SCOPES, confirmation_phrase: PHRASE, protected_tables: ['user_profiles', 'departments'] });
    if (p === '/v1/admin/test-data/preview' && method === 'POST') {
      calls.preview += 1;
      return json(r, PREVIEW);
    }
    if (p === '/v1/admin/test-data/execute' && method === 'POST') {
      const body = r.request().postDataJSON();
      calls.execute.push(body);
      return json(r, {
        effective_scopes: body.scopes,
        rows_deleted: { positions: 6, jd_versions: 8, criteria_versions: 9 },
        rows_total: 23,
        skipped_tables: [],
        storage: { skipped: true },
        storage_error: null,
      });
    }
    if (p === '/v1/admin/ai/active-config') return json(r, { active: true, source: 'environment', allowed_by_this_process: true, config: ACTIVE_LLM });
    if (p === '/v1/admin/worker/health') return json(r, WORKER_HEALTH);
    if (p === '/v1/admin/ai/options') return json(r, AI_OPTIONS);
    if (p === '/v1/admin/ai/config') return json(r, []);
    if (p === '/v1/admin/ai/auxiliary-drafts') return json(r, []);
    if (p === '/v1/admin/ltr/models') return json(r, []);
    if (p === '/v1/admin/ai/bge/route-set') return json(r, { route_set: null, enabled: false, worker_status: 'unknown', network_policy_external_allowed: false });
    if (p === '/v1/admin/ai/ltr/selection') return json(r, { selection: null, enabled: false, worker_status: 'unknown' });
    if (p === '/v1/admin/ai/reranker') return json(r, { enabled: false, selection: null, worker_status: 'unknown' });
    if (p === '/v1/admin/ai/usage-summary') return json(r, LLM_USAGE);
    return json(r, {});
  });

  const page = await c.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.goto(`${base}/admin`, { waitUntil: 'networkidle' });

  // Mở tab "Dọn dữ liệu test".
  await page.getByRole('tab', { name: 'Dọn dữ liệu test' }).click();
  await page.getByTestId('test-data-purge').waitFor();

  // Chốt 1: chưa chọn gì thì không xem trước được.
  const previewButton = page.getByTestId('purge-preview-button');
  assert.equal(await previewButton.isDisabled(), true, 'Nút xem trước phải tắt khi chưa chọn nhóm nào');

  // Chốt 2: nút xoá phải tắt trước khi xem trước, dù đã gõ đúng chuỗi.
  const executeButton = page.getByTestId('purge-execute-button');
  assert.equal(await executeButton.isDisabled(), true, 'Nút xoá phải tắt trước bước xem trước');

  // Ca máy chủ trả `confirmation_phrase` RỖNG: nút xoá phải vẫn tắt khi chưa
  // gõ gì. Trước đây `"" === ""` là khớp nên nút bật, tức bước xác nhận bị vô
  // hiệu hoàn toàn — người dùng bấm rồi mới ăn 422 từ máy chủ.
  if (PHRASE === '') {
    await page.getByRole('checkbox', { name: 'JD và rubric' }).check();
    await previewButton.click();
    await page.getByTestId('purge-preview-table').waitFor();
    assert.equal(await executeButton.isDisabled(), true,
      'Chuỗi xác nhận rỗng thì KHÔNG được coi là đã xác nhận');
    await browser.close();
    console.log('purge e2e (chuỗi rỗng): OK');
    return;
  }

  // Chọn JD — phải hiện cảnh báo "kéo theo Vị trí".
  await page.getByRole('checkbox', { name: 'JD và rubric' }).check();
  await page.getByText('Kéo theo: Vị trí tuyển dụng').waitFor();

  await previewButton.click();
  await page.getByTestId('purge-preview-table').waitFor();
  assert.equal(calls.preview, 1, 'Chỉ được gọi preview một lần');
  await page.getByText('A total of 23 rows across 3 tables will be deleted.').or(
    page.getByText('Tổng cộng 23 dòng trong 3 bảng sẽ bị xoá.')
  ).first().waitFor();

  // Phạm vi thực tế mở rộng phải được BÁO RA, không im lặng xoá thêm.
  // 2958e25 đổi câu giải thích sang scope_note do máy chủ soạn, nên kiểm theo
  // tiêu đề UI ghép từ implied_scopes và vế lý do của câu máy chủ trả về.
  const widened = page.getByTestId('purge-scope-widened');
  await widened.getByText(/Phạm vi xoá rộng hơn những gì bạn chọn: Vị trí tuyển dụng/).waitFor();
  await widened.getByText(/khoá ngoại chặn/).waitFor();

  // Cái không mất phải hiện rõ.
  await page.getByText('Những thứ KHÔNG bị xoá:').waitFor();

  // Chốt 3: gõ sai/thiếu thì nút xoá vẫn tắt.
  const input = page.getByTestId('purge-confirm-input');
  await input.fill('XOA DU LIEU');
  assert.equal(await executeButton.isDisabled(), true, 'Chuỗi chưa khớp thì nút xoá phải tắt');
  await page.getByText(/Chuỗi chưa khớp/).waitFor();

  // Gõ đúng (kèm khoảng trắng thừa — phải chấp nhận).
  await input.fill(`  ${PHRASE}  `);
  assert.equal(await executeButton.isDisabled(), false, 'Gõ đúng chuỗi thì nút xoá phải bật');

  await executeButton.click();
  await page.getByTestId('purge-result').waitFor();
  await page.getByText('Đã xoá 23 dòng.').waitFor();

  assert.equal(calls.execute.length, 1, 'Chỉ được gọi execute một lần');
  assert.deepEqual(calls.execute[0].scopes, ['JD'], 'Chỉ gửi phạm vi người dùng chọn; server tự mở rộng');
  assert.equal(calls.execute[0].confirmation.trim(), PHRASE, 'Phải gửi chuỗi xác nhận');

  // Đổi phạm vi sau khi xem trước phải làm mất hiệu lực preview cũ.
  await page.getByRole('checkbox', { name: 'Hồ sơ ứng viên và CV' }).check();
  assert.equal(await page.getByTestId('purge-preview-table').count(), 0, 'Preview cũ phải biến mất khi đổi phạm vi');
  assert.equal(await page.getByTestId('purge-execute-button').isDisabled(), true, 'Đổi phạm vi phải tắt lại nút xoá');

  assert.deepEqual(errors, [], `Không được có lỗi runtime: ${errors.join('; ')}`);
  await browser.close();
  console.log('purge e2e: OK');
})();
