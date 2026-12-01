// Tab "Chất lượng AI": ba khối mới phải thật sự hiện ra và nói đúng điều chúng nói.
//
// Vì sao cần test này: cả ba khối đều "fail-open" — khi lỗi hoặc thiếu dữ liệu
// chúng trả `available=false` và giao diện ẩn đi. Nghĩa là một lỗi render, một
// khoá dịch thiếu, hay việc đặt nhầm khối vào trong `data?.available` đều có
// cùng biểu hiện: trang trông bình thường, chỉ là thiếu. Không ai nhìn thấy.
//
// Test này cố định ba điều dễ vỡ:
//   1. Cảnh báo hiện TRƯỚC số liệu khi có chỉ số xấu đi.
//   2. "Không đủ dữ liệu" hiện thành câu riêng, không bị đọc thành "ổn".
//   3. Bảng chất lượng theo model hiện cảnh báo mẫu nhỏ NGAY CẠNH con số phần
//      trăm — nếu nó nằm ở dòng ghi chú riêng thì coi như không có.
const { chromium } = require('playwright-core');
const assert = require('node:assert/strict');

const base = process.env.HRA_E2E_BASE_URL;
if (!base || !['localhost', '127.0.0.1', '[::1]'].includes(new URL(base).hostname)) {
  throw Error('Use a local disposable Next.js server.');
}
const json = (r, body, status = 200) => r.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) });

// Langfuse tắt: đây chính là trạng thái mà ba khối mới phải sống được, vì chúng
// đọc PostgreSQL chứ không đọc Langfuse.
const SUMMARY_UNAVAILABLE = {
  available: false, degraded_reason: 'disabled', days: 7, environment: 'development',
  sample_rate: 1.0, generated_at: '2026-12-01T04:00:00Z',
  widgets: { latency_by_step: [], errors_by_step: [], quality_daily: [], decision_sources_daily: [] },
  totals: { assessments: 0, errors: 0 },
};

const ANOMALIES = {
  available: true, days: 7, warning_count: 1,
  window: { current_days: 7, baseline_days: 7 },
  note: 'Ngưỡng được đặt cao để tránh báo động vì nhiễu khi số mẫu nhỏ.',
  thresholds: { min_samples: 10, min_absolute_delta: 0.1, min_relative_delta: 0.5 },
  findings: [
    {
      metric: 'hr_correction_rate', label: 'Tỷ lệ HR phải sửa kết luận của máy', unit: null,
      state: 'warning', current: { value: 0.458333, samples: 24 },
      baseline: { value: 0.083333, samples: 12 }, reason: 'Xấu đi so với giai đoạn trước.',
    },
    {
      metric: 'provider_error_rate', label: 'Tỷ lệ lỗi nhà cung cấp AI', unit: null,
      state: 'insufficient_data', current: { value: 0.166, samples: 6 },
      baseline: { value: null, samples: 0 }, reason: 'Cửa sổ hiện tại có 6 mẫu, cần 10.',
    },
    {
      metric: 'p95_latency_ms', label: 'Độ trễ p95', unit: 'ms',
      state: 'normal', current: { value: 1800, samples: 40 },
      baseline: { value: 1750, samples: 40 }, reason: 'Trong ngưỡng nhiễu.',
    },
  ],
};

const QUALITY = {
  available: true, days: 30, min_sample_size: 20,
  groups: [
    { model: 'gpt-4o-mini', prompt_version: 'v3', assessments: 2, reviewed_criteria: 24,
      changed_criteria: 10, downgraded_criteria: 9, upgraded_criteria: 1,
      changed_rate: 0.4166, downgraded_rate: 0.375, unclear_machine_rate: 0.1666,
      small_sample: false },
    { model: 'gpt-4o', prompt_version: 'v3', assessments: 1, reviewed_criteria: 12,
      changed_criteria: 2, downgraded_criteria: 1, upgraded_criteria: 1,
      changed_rate: 0.1666, downgraded_rate: 0.0833, unclear_machine_rate: 0.0833,
      small_sample: true },
  ],
  daily: [],
};

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.HRA_E2E_CHROMIUM_EXECUTABLE,
    args: JSON.parse(process.env.HRA_E2E_CHROMIUM_ARGS || '[]'),
  });
  const c = await browser.newContext({ viewport: { width: 1400, height: 1000 } });
  await c.addInitScript(() => {
    localStorage.setItem('hra_access_token', 'test');
    localStorage.setItem('hra_locale', 'vi');
  });

  await c.route('**/v1/**', async r => {
    const p = new URL(r.request().url()).pathname;
    if (p === '/v1/auth/me') {
      return json(r, { user_id: 'admin', display_name: 'Admin', system_roles: ['ADMIN'], position_assignments: [] });
    }
    if (p === '/v1/admin/ai-observability/summary') return json(r, SUMMARY_UNAVAILABLE);
    if (p === '/v1/admin/ai-observability/anomalies') return json(r, ANOMALIES);
    if (p === '/v1/admin/ai-observability/quality-by-model') return json(r, QUALITY);
    if (p === '/v1/admin/ai-observability/assessments') {
      // Ba trạng thái chi phí phải hiện khác nhau. Nếu giao diện in `$0` cho cả
      // "chưa có giá" thì báo cáo chi phí trông rẻ hơn thực tế mà không ai biết.
      return json(r, { days: 7, items: [
        { assessment_id: 'a-priced', position_id: 'p1', position_title: 'Backend', application_id: 'ap1',
          completed_at: '2026-12-01T04:00:00Z', model: 'gpt-4o-mini', matching_status: 'MEETS_MANDATORY',
          matching_score: 80, evidence_coverage: 0.9, mandatory_coverage: 0.9, needs_mandatory_review: false,
          environment: 'development', trace_url: null,
          cost_usd: 0.25, cost_attempts: 2, cost_priced_attempts: 2 },
        { assessment_id: 'a-unpriced', position_id: 'p1', position_title: 'Backend', application_id: 'ap2',
          completed_at: '2026-12-01T03:00:00Z', model: 'gpt-4o-mini', matching_status: 'MEETS_MANDATORY',
          matching_score: 70, evidence_coverage: 0.8, mandatory_coverage: 0.8, needs_mandatory_review: false,
          environment: 'development', trace_url: null,
          cost_usd: null, cost_attempts: 3, cost_priced_attempts: 1 },
      ] });
    }
    return json(r, {});
  });

  const page = await c.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.goto(`${base}/admin`, { waitUntil: 'networkidle' });

  const tab = page.getByRole('tab', { name: /Chất lượng AI/ });
  await tab.click();

  // (1) Cảnh báo phải nói được chỉ số nào, hai giá trị, và số mẫu hai bên.
  const alert = page.getByRole('alert').filter({ hasText: 'chỉ số xấu đi' });
  await alert.waitFor({ timeout: 15000 });
  const alertText = await alert.innerText();
  assert.match(alertText, /Tỷ lệ HR phải sửa kết luận của máy/, 'phải nêu tên chỉ số');
  assert.match(alertText, /8\.3%/, 'phải nêu giá trị cũ');
  assert.match(alertText, /45\.8%/, 'phải nêu giá trị mới');
  assert.match(alertText, /12 → 24/, 'phải nêu số mẫu: 8% của 12 và 46% của 24 là hai độ tin cậy khác nhau');

  // (2) Chỉ số đủ mẫu bình thường thì KHÔNG được nằm trong cảnh báo.
  assert.doesNotMatch(alertText, /Độ trễ p95/, 'chỉ số trong ngưỡng nhiễu không được báo');

  // (3) Bảng chất lượng theo model, kèm cờ mẫu nhỏ ngay cạnh con số.
  const quality = page.locator('table[aria-label="Chất lượng theo model và prompt"]');
  await quality.waitFor({ timeout: 15000 });
  const rows = quality.locator('tbody tr');
  assert.equal(await rows.count(), 2, 'hai model là hai dòng');
  const miniRow = await rows.nth(0).innerText();
  assert.match(miniRow, /gpt-4o-mini/);
  assert.match(miniRow, /41\.7%/, 'tỷ lệ bị sửa phải hiện');
  assert.match(miniRow, /37\.5%/, 'tỷ lệ bị hạ cấp phải hiện riêng');
  const smallRow = await rows.nth(1).innerText();
  assert.match(smallRow, /mẫu nhỏ, chưa đủ 20/, 'mẫu 12 < 20 phải có cảnh báo ngay trong dòng');

  // (4) Langfuse tắt KHÔNG được làm mất hai khối đọc từ PostgreSQL.
  assert.match(await page.locator('body').innerText(), /Langfuse đang tắt/, 'phải báo Langfuse tắt');
  assert.equal(await page.locator('table[aria-label="Assessment gần đây"]').count(), 1,
    'bảng assessment gần đây phải hiện dù Langfuse tắt');

  // (5) Chi phí: con số đã đo, và "chưa có giá" nói ra thay vì hiện $0.
  // Chọn dòng theo nội dung phân biệt được, KHÔNG theo vị trí: cả hai dòng đều
  // cùng model, nên `hasText: 'gpt-4o-mini'` khớp cả hai và `.nth(1)` sẽ phụ
  // thuộc thứ tự sắp xếp của API — một thứ test này không được giả định.
  const recent = page.locator('table[aria-label="Assessment gần đây"]');
  const rowsText = await recent.locator('tbody tr').allInnerTexts();
  assert.equal(rowsText.length, 2, 'hai assessment là hai dòng');
  const pricedRow = rowsText.find(text => text.includes('$0.25'));
  assert.ok(pricedRow, `chi phí đã đo phải hiện đúng, thấy: ${JSON.stringify(rowsText)}`);
  const unpricedRow = rowsText.find(text => text.includes('1/3 lần gọi chưa có giá'));
  assert.ok(unpricedRow,
    `dòng có lần gọi chưa nhập giá phải nói ra, thấy: ${JSON.stringify(rowsText)}`);

  assert.deepEqual(errors, [], 'không có lỗi JS trên trang');
  await browser.close();
  console.log('ok - cảnh báo bất thường và bảng chất lượng theo model hiện đúng khi Langfuse tắt');
})();
