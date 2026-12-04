# Triển khai và vận hành

Hướng dẫn chi tiết từng bước nằm ở `LOCAL_DEV.md` (chạy trên máy), `doc/VPS_DEPLOYMENT.md` (máy chủ Ubuntu + Docker + nginx),
`DEPLOYMENT.md` (migration, AI, retention, worker) và `docs/RUNBOOK.md` (sự cố). Tài liệu này là bản tổng hợp.

## 1. Môi trường

| Môi trường | `APP_ENV` | Đặc điểm |
|---|---|---|
| Máy dev | `development` | `AUTH_BACKEND=local`, `STORAGE_BACKEND=local`, có thể dùng `LLM_PROVIDER=mock`; được echo OTP/đặt lại mật khẩu |
| Test tự động | `testing` | Worker không chạy; DB test tên phải kết thúc bằng `_test` |
| Staging | `staging` | Như production về kiểm tra khởi động (ClamAV bắt buộc cho kênh công khai); chỉ dữ liệu tổng hợp |
| Production | `production` | Chưa sẵn sàng (xem [01_PRD.md](01_PRD.md#9-trạng-thái-và-việc-còn-lại-trước-production)) |

Kiểm tra khi khởi động (`core/config.py`), API **không chạy** nếu vi phạm:

- `AUTH_BACKEND=local` cần `SUPABASE_JWT_SECRET` ≥ 32 ký tự.
- `LLM_PROVIDER=mock`, `RETENTION_OTP_DEV_ECHO`, `PASSWORD_RESET_DEV_ECHO` chỉ ở development/testing.
- Ngoài development/testing: bật cổng công khai, API ngoài hoặc Gmail thì bắt buộc `MALWARE_SCAN_MODE=clamav`
  (cổng công khai thêm `PUBLIC_INTAKE_IP_SALT` ≥ 16 ký tự và `PUBLIC_INTAKE_TRUSTED_PROXY_HOPS` ≥ 1; Gmail thêm khóa mã hóa).

## 2. Chạy trên máy (không cần Supabase)

Yêu cầu: Python 3.11+, Node.js 20+, PostgreSQL 16 (pgvector tùy chọn); Tesseract nếu cần OCR.

```bash
# Backend
cd backend
python -m venv .venv
.venv/Scripts/pip install -e ".[dev]"            # macOS/Linux: .venv/bin/pip
.venv/Scripts/python scripts/setup_local_db.py --admin-url "postgresql://postgres:<mật khẩu>@127.0.0.1:5432/postgres" --write-env
.venv/Scripts/uvicorn app.main:app --port 8000   # worker chạy kèm

# Frontend
cd frontend
npm ci && npm run dev                            # http://localhost:3000
```

Mở `http://localhost:3000/bootstrap`, nhập `ADMIN_BOOTSTRAP_TOKEN` (trong `backend/.env`) để tạo Admin đầu tiên, rồi xóa dòng đó khỏi `.env`.
Đăng nhập sai 5 lần liên tiếp khóa tài khoản 15 phút.

## 3. Triển khai máy chủ (Docker Compose)

```mermaid
flowchart LR
  I([Internet]) -->|443| N[nginx + TLS]
  N -->|127.0.0.1:3000| F[frontend container]
  F -->|http://backend:8000| B[backend container<br/>API + worker]
  B --> DB[(PostgreSQL<br/>TLS, CA mount)]
  B --> V[(volume cv_storage)]
  B --> C[ClamAV clamd]
  B --> L[LLM nội bộ]
```

Các bước chính (chi tiết `doc/VPS_DEPLOYMENT.md`):

1. Cài Docker, nginx, certbot; lấy mã theo **commit đã duyệt**.
2. Tạo `.env` (bí mật, DB, AI, storage); file CA PostgreSQL cho `docker-compose.vps.yml`.
3. Áp migration theo thứ tự tên file.
4. `docker compose -f docker-compose.yml -f docker-compose.vps.yml up -d --build`. Cổng mặc định chỉ bind `127.0.0.1`.
5. nginx: HTTPS, `proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;`, `client_max_body_size 11m;` cho `/v1/public/`.
   **Không** để Next.js lộ trực tiếp ra Internet khi bật cổng công khai.
6. Bootstrap Admin, smoke test (`/health`, `/health/ready`, đăng nhập, tạo vị trí, tải CV tổng hợp).

Không dùng Docker: `doc/VPS_DEPLOYMENT_NO_DOCKER.md`.

## 4. Cập nhật phiên bản

1. Đọc thay đổi migration và biến môi trường mới (`docs/CONFIG.md` được sinh tự động từ `config.py`).
2. **Drain worker**: chờ không còn tác vụ `PENDING`/`PROCESSING` (`GET /v1/admin/worker/health`), hoặc chấp nhận job được khôi phục sau khởi động.
3. Sao lưu DB và storage.
4. Áp migration mới, rồi triển khai backend và frontend **cùng lúc** (kiểu API và phiên bản thông báo đồng ý phải khớp hai phía).
5. Smoke test. Rollback: quay về image cũ; migration viết dạng chỉ thêm nên mã cũ thường chạy được trên schema mới, nhưng phải kiểm tra từng lần.

## 5. Giám sát

| Kiểm tra | Cách |
|---|---|
| API sống | `GET /health` |
| API nối DB | `GET /health/ready` (503 nếu không) |
| Hàng đợi và worker | `GET /v1/admin/worker/health` (Admin): job chờ/đang chạy, heartbeat quá 2 phút, chạy quá 30 phút, lỗi/khôi phục 24 giờ |
| Cấu hình AI | Trang `/admin` hoặc `GET /v1/admin/ai/active-config` |
| Audit | `GET /v1/admin/audit/verify`, kỳ vọng `valid=true` |
| Semantic / Langfuse | `GET /v1/admin/semantic/health`, `GET /v1/admin/langfuse/health` |

Endpoint worker health **không chứng minh** worker còn sống; cần giám sát process và log từ bên ngoài (systemd/Docker healthcheck, cảnh báo log).

## 6. Sự cố thường gặp

| Sự cố | Xử lý |
|---|---|
| Quên mật khẩu Admin | Admin khác đặt lại → trang `/admin-recovery` → `python scripts/reset_admin_password.py --email <email>` (in mật khẩu tạm một lần, ghi audit) |
| Worker kẹt | Xem worker health và log; **không** sửa `operations.status` bằng tay; khởi động lại đúng process API; job tự được nhận lại khi lock cũ giải phóng |
| CV cần HR xem lại | Trang ứng viên → **Xử lý lại CV** |
| Đổi tiêu chí / profile / model | Trang xếp hạng → **Chạy đánh giá** (`POST /v1/assessments/run/{position_id}`) |
| Job xóa dữ liệu `FAILED` | Sửa nguyên nhân (storage), thực thi lại case từ giao diện; không đánh dấu hoàn tất bằng SQL |
| Audit `valid=false` | Dừng retention, giữ nguyên hiện trạng, điều tra với DBA |

## 7. Đổi bí mật

| Bí mật | Cách đổi | Ảnh hưởng |
|---|---|---|
| API key AI nhập ở giao diện | Tạo cấu hình mới với key mới, test kết nối, kích hoạt | Không |
| `LLM_API_KEY` | Sửa `.env`, khởi động lại | Không |
| `AI_CONFIG_ENCRYPTION_KEY` | Sửa `.env` | Key đã lưu không giải mã được: nhập lại; Gmail phải kết nối lại nếu dùng chung khóa |
| `SUPABASE_JWT_SECRET` (local) | Sửa `.env` | Mọi phiên hết hiệu lực |
| Khóa website đối tác | `scripts/intake_clients.py create`, cập nhật website, `revoke` khóa cũ | Không |
| `ADMIN_RECOVERY_KEY` | Đổi, khởi động lại | Không |

## 8. Công việc định kỳ

| Việc | Tần suất | Cách |
|---|---|---|
| Chu kỳ retention (tạo case, nhắc hạn) | Hằng giờ / hằng ngày | `RETENTION_SCHEDULER_ENABLED=true` hoặc cron `python scripts/run_retention_cycle.py` (an toàn khi chạy lại); **không tự xóa** |
| Kiểm tra audit | Hằng tuần | `GET /v1/admin/audit/verify` |
| Sao lưu DB và storage | Hằng ngày | Theo chính sách hạ tầng |
| Quét lỗ hổng dependency, image | Hằng tháng | `npm audit`, quét image |
| Xem báo cáo chất lượng AI | Hằng tháng | `/reports/ai-quality`, kiểm định mẫu ở `/quality` |

## 9. Script vận hành (`backend/scripts/`)

| Script | Việc |
|---|---|
| `setup_local_db.py` | Tạo DB, áp migration, ghi `.env` cho máy dev |
| `reset_admin_password.py` | Đặt lại mật khẩu Admin (cần quyền DB) |
| `intake_clients.py` | Tạo / thu hồi khóa cho website ứng viên |
| `run_retention_cycle.py` | Chạy một chu kỳ retention |
| `purge_test_cv_data.py` | Xóa toàn bộ CV trên **môi trường thử nghiệm** (cần `--confirm`) |
| `export_openapi.py` | Sinh `frontend/openapi.json` (`--check` trong CI) |
| `generate_config_doc.py` | Sinh `docs/CONFIG.md` từ `config.py` (`--check` trong CI) |
| `backfill_cross_duplicates.py`, `repair_short_phones.py` | Sửa dữ liệu một lần |
