# Kiểm thử và chất lượng

## 1. Tổng quan

| Lớp | Công cụ | Vị trí | Quy mô (04/12/2026) |
|---|---|---|---|
| Backend: test thuần | pytest | `backend/tests/` | Chạy được không cần DB |
| Backend: test tích hợp | pytest + PostgreSQL thật | `backend/tests/` (cần `TEST_DATABASE_URL`) | Cả bộ: **1030 passed**, 6 skipped, 2 xfailed |
| Frontend: unit | `node --test` | `frontend/tests/*.test.cjs` | **68 test**, đều qua |
| Frontend: E2E | Playwright (`playwright-core`) | `frontend/tests/*.e2e.cjs` | Chạy tay trên môi trường dùng một lần |
| Cổng công khai qua trình duyệt | pytest + Chromium | `backend/tests/test_public_intake_browser.py` | Nối Next proxy, API, PostgreSQL, worker, tùy chọn ClamAV |
| Tĩnh | ruff (lint + format), ESLint, `tsc` | CI | Bắt buộc qua |

Backend có 54 file test, phủ: phân quyền, luồng Phase 1–2, tiêu chí và trọng số, OCR và bảo mật file, che PII và tên,
cổng công khai và Talent Pool, API đối tác, Gmail, thư ứng viên, phỏng vấn, scorecard, retention và audit, tài khoản và khôi phục,
Langfuse, cấu hình AI.

## 2. Chạy test

### Backend

```bash
cd backend
python -m ruff check app tests scripts
python -m ruff format --check app tests scripts
python -m pytest -q                                   # chỉ test thuần nếu không có TEST_DATABASE_URL
TEST_DATABASE_URL=postgresql://<user>:<pass>@127.0.0.1:5432/hra_local_test python -m pytest -q
```

- `TEST_DATABASE_URL` **phải** trỏ tới DB cục bộ tên kết thúc bằng `_test`; conftest từ chối địa chỉ khác. Fixture xóa sạch bảng trước mỗi test.
- Tạo DB test: `python scripts/setup_local_db.py --database hra_local_test`.
- Không chạy hai lệnh pytest cùng lúc trên một DB test.
- Windows: thêm `--basetemp=C:/t1 -p no:cacheprovider` để tránh đường dẫn quá dài.

### Frontend

```bash
cd frontend
npm run type-check && npm run lint && npm run test:unit && npm run build
npm run check:types-gen      # kiểu sinh từ OpenAPI có khớp không
```

Test UI đọc mã nguồn (`readSource()`) hoặc nạp hàm thuần (`loadTs()`) từ `tests/helpers/source.cjs`; file test mới phải đăng ký trong script `test:unit`.

### E2E (chỉ môi trường dùng một lần, dữ liệu tổng hợp)

| Lệnh | Kiểm tra |
|---|---|
| `npm run test:e2e:accounts` | Bootstrap, quản trị tài khoản, đổi mật khẩu tạm, phân quyền, mobile; giả lập toàn bộ `/v1` |
| `npm run test:e2e:synthetic` | Đăng nhập, ngôn ngữ, JD, profile, ghi chú HR, Admin AI, quyền HM, lỗi backend, mobile; **có ghi dữ liệu** |
| `npm run test:e2e:quality` | Kiểm định chất lượng và trùng lặp |

Chi tiết biến môi trường và fixture: `frontend/tests/README.md`.

## 3. CI (`.github/workflows/ci.yml`)

Chạy khi push lên `main` / `arena/**` và khi mở pull request (bỏ qua thay đổi chỉ có file `.md`).

| Job | Bước |
|---|---|
| `backend-unit` | Cài backend → pytest (không DB) → ruff check → ruff format --check → kiểm tra tên migration → `openapi.json` khớp mã → `docs/CONFIG.md` khớp `config.py` |
| `frontend` | `npm ci` → test i18n → kiểu sinh từ OpenAPI khớp → type-check → lint → build |
| `backend-integration` | PostgreSQL service → tạo DB test dùng một lần → áp migration theo thứ tự → pytest đầy đủ → xuất báo cáo và chú thích lỗi |

Lưu ý: CI frontend hiện chạy `test:i18n`, chưa chạy toàn bộ `test:unit`; nên chạy `npm run test:unit` trước khi mở PR.

## 4. Đánh giá chất lượng AI

### 4.1 Chất lượng JD–CV matching

Do bên **AI Core** đánh giá (bộ dữ liệu, chỉ số, ngưỡng phát hành). Phía HRApp chỉ cần các endpoint ở mục 4.2 và [05_API.md](05_API.md#414-đánh-giá-và-xếp-hạng).

### 4.2 Trong vận hành

| Công cụ | Dùng để |
|---|---|
| `/reports/ai-quality` | Xu hướng chất lượng, phân tích theo tiêu chí, hiệu chỉnh bằng chứng, mốc sự kiện (đổi model…) |
| Tỷ lệ override | Quyết định của HR ngược với gợi ý, kèm lý do |
| Xác nhận bằng chứng | HR xác nhận / phản bác từng bằng chứng |
| Kiểm định (`/quality`) | HR Lead lấy mẫu assessment, gắn cờ lỗi, kết luận `CORRECT` / `ISSUES_FOUND` |
| Xuất golden set | `GET /v1/analytics/quality/golden-set/export` để bổ sung bộ đánh giá |


## 5. Dữ liệu test

- **Chỉ dùng CV tổng hợp.** Không đưa CV thật vào repo, test hay môi trường chưa được phê duyệt.
- Dữ liệu tổng hợp: `staging/synthetic/` (ứng viên mẫu, bộ CV có nhãn), `backend/tests/fixtures/`.
- Xóa CV trên môi trường thử nghiệm: `python scripts/purge_test_cv_data.py --confirm PURGE_ALL_CV_KEEP_ACCOUNTS`.

## 6. Tiêu chí hoàn thành một thay đổi

- [ ] Kiểm tra quyền ở đầu endpoint mới, thêm dòng vào bảng quyền (`docs/PERMISSIONS.md`) nếu là hành động mới.
- [ ] Ghi audit cho thay đổi dữ liệu, không có PII trong metadata.
- [ ] Test backend (thuần và tích hợp) và frontend qua; ruff, ESLint, type-check sạch.
- [ ] Đổi model API → chạy `export_openapi.py` và `npm run gen:types`; đổi `config.py` → chạy `generate_config_doc.py`.
- [ ] Chuỗi giao diện mới có bản tiếng Anh trong `en.json`; màu dùng token theme.
- [ ] Thay đổi chạm luồng chính (tạo vị trí, tải CV, duyệt tiêu chí, shortlist) đã thử trên trình duyệt với tài khoản test cục bộ.
- [ ] Đổi matching → tăng version và chạy đánh giá ở mục 4.1.
- [ ] Migration mới đặt tên đúng quy ước, chạy lại được.
