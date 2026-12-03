# Kiến trúc

Tài liệu cho người tiếp nhận: các thành phần chạy ở đâu, gọi nhau thế nào, và mã nằm ở thư mục nào.
Thiết kế gốc (BRD/PRD, sơ đồ Phase 1) nằm trong `doc/`; tài liệu này mô tả **mã hiện tại**.

## Sơ đồ tổng quát

```mermaid
flowchart LR
  subgraph Browser
    UI[HR / HM / Admin<br/>Next.js pages]
    APPLY[Ứng viên<br/>/apply]
  end
  subgraph Frontend[frontend - Next.js 15]
    PROXY["/v1/[...path] proxy"]
  end
  subgraph Backend[backend - FastAPI, một process]
    API[app/api/*<br/>routers] --> SVC[app/services/*]
    WORKER[ProcessingWorker<br/>thread]
    RET[retention_scheduler<br/>thread, tắt mặc định]
    MAIL[mail_listener<br/>thread, tắt mặc định]
  end
  DB[(PostgreSQL<br/>schema app_private<br/>+ pgvector)]
  STORE[(Storage<br/>local hoặc Supabase)]
  LLM[LLM OpenAI-compatible]
  EXT[ClamAV · SMTP · Gmail Pub/Sub<br/>BGE · Langfuse · Google OAuth]

  UI --> PROXY
  APPLY --> PROXY
  PROXY --> API
  SVC --> DB
  SVC --> STORE
  SVC --> LLM
  WORKER --> DB
  WORKER --> STORE
  WORKER --> LLM
  RET --> DB
  MAIL --> DB
  SVC -.-> EXT
```

- Trình duyệt chỉ gọi **cùng origin**: mọi request `/v1/...` đi qua route proxy của Next.js
  (`frontend/src/app/v1/[...path]/route.ts`), proxy chuyển tiếp tới `API_INTERNAL_URL` (mặc định `http://127.0.0.1:8000`).
- Backend là **một process FastAPI**. Worker xử lý CV, scheduler retention và listener Gmail là thread chạy trong chính process đó,
  được khởi động ở `backend/app/main.py` (`startup_event`). Không có hàng đợi ngoài: hàng đợi là bảng `app_private.operations`.
- Dữ liệu nghiệp vụ nằm trong schema `app_private` của PostgreSQL. Migration ở `supabase/migrations/`, áp theo thứ tự tên file
  (xem [CONTRIBUTING.md](CONTRIBUTING.md#migration-database)).

## Backend (`backend/app/`)

| Thư mục | Vai trò |
|---|---|
| `main.py` | Tạo app, CORS, giới hạn body cho endpoint công khai, handler lỗi, `/health`, `/health/ready`, khởi động các thread nền |
| `api/` | Router theo nghiệp vụ (`positions.py`, `criteria.py`, `applications.py`, `shortlist.py`, `retention.py`…). Kiểm tra quyền rồi gọi service/repository |
| `core/` | `config.py` (biến môi trường, xem [CONFIG.md](CONFIG.md)), `security.py` (xác thực token), `access.py` + `permissions.py` (phân quyền, xem [PERMISSIONS.md](PERMISSIONS.md)), `exceptions.py`, `logging.py` |
| `services/` | Logic nghiệp vụ, chia theo khu vực: `positions/`, `criteria/`, `applications/`, `intake/` (đọc file, OCR, che PII, trùng lặp, Gmail, cổng công khai), `matching/` (rule tất định, LLM fallback, semantic, LTR), `candidates/` (thư, phỏng vấn, Talent Pool), `retention/`, `accounts/`, `ai/` (client LLM, cấu hình AI, Langfuse), `quality/`, `rubric_library/` |
| `workers/processing/` | Worker: `loop.py` (nhận job, khóa, heartbeat), `extraction.py`, `assessment.py`, `ranking.py`, `semantic.py` |
| `workers/retention_scheduler.py`, `workers/mail_listener.py` | Hai thread nền tùy chọn |
| `db/database.py` | Engine SQLAlchemy và `SessionLocal`. Truy vấn viết bằng SQL thuần (`text(...)`), không dùng ORM model |

Endpoint viết dạng `def` đồng bộ (FastAPI chạy trong threadpool), vì truy vấn DB là đồng bộ. Chỉ endpoint gọi LLM trực tiếp
(ví dụ tạo tiêu chí nháp) mới là `async def`.

### Worker xử lý CV

Hàng đợi: bảng `app_private.operations`, mỗi dòng có `capability`:

| Capability | Việc làm | Mã |
|---|---|---|
| `CV_PROCESSING` | Đọc PDF/DOCX/ảnh (OCR khi cần), che PII, lưu text đã che, trích profile, phát hiện trùng | `workers/processing/extraction.py` |
| `ASSESSMENT` | Đánh giá từng hồ sơ theo bộ tiêu chí đã duyệt | `workers/processing/assessment.py` |
| `RANKING` | Tạo snapshot xếp hạng cho vị trí | `workers/processing/ranking.py` |
| `TALENT_POOL_SCAN` | Chấm hồ sơ trong Talent Pool cho một vị trí (chỉ rule, không gọi LLM) | `services/candidates/talent_pool_scan.py` |

- Mỗi lần chạy giữ **advisory lock** của PostgreSQL theo session, ghi `worker_token` và heartbeat; trước khi commit worker kiểm tra
  mình vẫn là chủ job (fencing). Worker mới tự nhận lại job `PROCESSING` khi lock cũ được giải phóng.
- Cuộc gọi AI là **at-least-once**: khi khôi phục, model có thể bị gọi lại. Kết quả trong DB được đối chiếu, file trong storage có thể còn bản thừa.
- Vận hành và xử lý worker kẹt: [RUNBOOK.md](RUNBOOK.md#worker-kẹt-hoặc-hàng-đợi-không-chạy).

### Matching (tóm tắt)

Rule tất định chạy trước cho kỹ năng, số năm, bằng cấp, chứng chỉ, ngoại ngữ; LLM chỉ xử lý tiêu chí rule chưa quyết định được.
Điểm, độ phủ bằng chứng và thứ hạng do code tính, không do LLM. Mỗi assessment có fingerprint, chạy lại cùng đầu vào thì dùng lại kết quả.
Chi tiết: `doc/MATCHING_STABILITY.md` và [ADR 0001](adr/0001-deterministic-matching-first.md).

## Xác thực: hai chế độ

Chọn bằng `AUTH_BACKEND` (`core/config.py`):

| | `supabase` (mặc định) | `local` |
|---|---|---|
| Ai cấp token | Supabase Auth | Backend (`services/accounts/local_auth.py`): mật khẩu băm scrypt trong `app_private.local_credentials` |
| Kiểm tra token | `core/security.py`: JWKS (ES256/RS256…) lấy từ `SUPABASE_URL`, hoặc HS256 bằng `SUPABASE_JWT_SECRET` | HS256 ký bằng `SUPABASE_JWT_SECRET` (bắt buộc ≥ 32 ký tự) |
| Dùng khi | Có project Supabase | PostgreSQL thường, chạy trên máy (`LOCAL_DEV.md`) hoặc máy chủ riêng |

Cả hai chế độ dùng chung bộ kiểm tra token. Sau khi token hợp lệ, `get_active_user` kiểm tra tài khoản `ACTIVE` và token cấp sau
`tokens_valid_after` (đổi/đặt lại mật khẩu thu hồi các phiên cũ); `get_current_user` chặn thêm tài khoản còn mật khẩu tạm.

Ứng viên trên `/apply` không dùng các tài khoản này: đăng nhập Google tùy chọn (`CANDIDATE_ACCOUNTS_ENABLED`, `api/candidate_accounts.py`).

## Lưu trữ file

`STORAGE_BACKEND=local` lưu dưới `LOCAL_STORAGE_PATH`; `supabase` dùng hai bucket private (`cv-originals`, `cv-extracted-text`) qua service role.
Text trích xuất (đã che PII) lưu theo thư mục token của từng lần chạy; tham chiếu hiện hành nằm trong `document_processing_runs`.

## Kênh nhận CV

| Kênh | Bật bằng | Mã |
|---|---|---|
| HR tải lô trong ứng dụng | luôn có | `api/applications.py`, `components/positions/CVIntakePanel.tsx` |
| Cổng công khai `/apply` | `PUBLIC_INTAKE_ENABLED` | `api/public_intake.py`, `services/intake/submission.py` |
| API cho website ứng viên bên ngoài (`/v1/intake`, header `X-Intake-Key`) | `INTAKE_API_ENABLED` | `api/partner_intake.py`, `scripts/intake_clients.py` |
| Hộp thư Gmail tuyển dụng | `GMAIL_INTAKE_ENABLED` | `workers/mail_listener.py`, `services/intake/mail_intake.py` |

Ngoài môi trường development/testing, ba kênh công khai bắt buộc `MALWARE_SCAN_MODE=clamav` (kiểm tra trong `config.py`).

## Frontend (`frontend/src/`)

| Thư mục | Vai trò |
|---|---|
| `app/` | Trang theo App Router. Trang lớn tách `hooks/` (dữ liệu, polling) và `_components/` (giao diện) cạnh `page.tsx` |
| `components/` | Thành phần dùng chung: `layout/`, `common/`, `candidates/`, `positions/`, `public/`, `workflow/`… |
| `lib/api/` | Client gọi API, mỗi khu vực một file (`positions.ts`, `criteria.ts`…), cùng `client.ts` (axios, token, lỗi) |
| `types/api.gen.ts` | Kiểu sinh từ OpenAPI của backend (`npm run gen:types`; CI kiểm tra không lệch) |
| `hooks/` | Hook dùng chung (`useAsync`). Hộp xác nhận `useConfirm()` ở `components/common/ConfirmProvider.tsx` |
| `i18n/` | Việt–Anh, xem [CONTRIBUTING.md](CONTRIBUTING.md#đa-ngôn-ngữ-i18n) |
| `lib/theme.ts` | Theme MUI và màu |

Token đăng nhập của HR lưu trong `localStorage` và gắn vào header `Authorization` ở `lib/api/client.ts`.

## Tài liệu liên quan

- [PERMISSIONS.md](PERMISSIONS.md): ai làm được gì
- [DOMAIN_FLOWS.md](DOMAIN_FLOWS.md): các luồng nghiệp vụ chính
- [CONFIG.md](CONFIG.md): biến môi trường
- [RUNBOOK.md](RUNBOOK.md): vận hành và sự cố
- [adr/](adr/): các quyết định thiết kế quan trọng
- `LOCAL_DEV.md` (chạy trên máy), `DEPLOYMENT.md` và `doc/VPS_DEPLOYMENT.md` (triển khai)
