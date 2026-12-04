# Kiến trúc hệ thống

Mô tả kiến trúc **mã hiện tại** (nhánh `refactor/handover`). Sơ đồ viết bằng Mermaid, xem được trên GitHub hoặc VS Code.
Các quyết định thiết kế quan trọng được giải thích ở mục 8 và trong `docs/adr/`.

## 1. Tổng quan

| Thành phần | Công nghệ | Vai trò |
|---|---|---|
| Frontend | Next.js 15 (App Router), React, MUI 5, TypeScript | Giao diện nội bộ cho HR/HM/Admin; cổng ứng tuyển công khai `/apply`; proxy `/v1/*` tới backend |
| Backend | Python 3.11+, FastAPI, SQLAlchemy (SQL thuần qua `text()`) | API REST, phân quyền, nghiệp vụ, worker xử lý CV chạy trong cùng process |
| CSDL | PostgreSQL 16, schema `app_private`; pgvector (tùy chọn) | Dữ liệu nghiệp vụ, hàng đợi tác vụ, audit |
| Lưu trữ file | Ổ đĩa local hoặc Supabase Storage (bucket private) | CV gốc và text đã che PII |
| Xác thực | Supabase Auth, hoặc chế độ `local` (backend tự cấp token) | Đăng nhập nội bộ |
| AI | Endpoint tương thích OpenAI (`/chat/completions`); AI giả lập cho dev | Đề xuất tiêu chí, trích profile, đánh giá tiêu chí rule chưa quyết định |
| Dịch vụ phụ (tùy chọn) | Tesseract OCR, ClamAV, SMTP, Gmail API + Pub/Sub, BGE embedding, Langfuse, Google OAuth | OCR, quét mã độc, gửi thư, nhận CV qua email, semantic, quan sát AI, đăng nhập ứng viên |

## 2. Sơ đồ ngữ cảnh

```mermaid
flowchart TB
  HR([HR Recruiter / HR Lead])
  HM([Hiring Manager])
  AD([Admin])
  CA([Ứng viên])
  EXTSITE([Website ứng viên<br/>bên ngoài - tương lai])
  subgraph HRA[VinUni HRApp]
    SYS[Frontend + Backend + PostgreSQL]
  end
  LLM[[LLM nội bộ / OpenAI-compatible]]
  MAIL[[SMTP · Gmail]]
  AV[[ClamAV]]
  GOOG[[Google OAuth]]

  HR --> SYS
  HM --> SYS
  AD --> SYS
  CA -->|/apply| SYS
  EXTSITE -->|/v1/intake + X-Intake-Key| SYS
  SYS -->|text đã che PII| LLM
  SYS <--> MAIL
  SYS --> AV
  SYS <--> GOOG
```

## 3. Sơ đồ thành phần

```mermaid
flowchart LR
  subgraph Browser
    UI[Trang nội bộ<br/>Next.js]
    APPLY["/apply"]
  end
  subgraph Frontend[frontend - Next.js]
    PROXY["route /v1/[...path]<br/>proxy cùng origin"]
  end
  subgraph Backend[backend - một process FastAPI]
    API[api/* routers] --> SVC[services/*]
    SVC --> REPO[repository.py<br/>SQL]
    WORKER[Worker xử lý CV<br/>thread]
    RET[Retention scheduler<br/>thread, tắt mặc định]
    MAILL[Gmail listener<br/>thread, tắt mặc định]
  end
  DB[(PostgreSQL<br/>app_private)]
  ST[(Storage)]
  LLM[LLM]

  UI --> PROXY
  APPLY --> PROXY
  PROXY --> API
  REPO --> DB
  SVC --> ST
  SVC --> LLM
  WORKER --> DB
  WORKER --> ST
  WORKER --> LLM
  RET --> DB
  MAILL --> DB
```

Điểm chính:

- Trình duyệt **chỉ gọi cùng origin**. Route `frontend/src/app/v1/[...path]/route.ts` chuyển tiếp tới `API_INTERNAL_URL`
  (mặc định `http://127.0.0.1:8000`). Backend không cần lộ ra Internet.
- Backend là **một process**. Worker, scheduler retention và listener Gmail là thread khởi động trong `startup_event` của `app/main.py`.
- **Không có message broker.** Hàng đợi là bảng `app_private.operations`.

## 4. Kiến trúc backend

### 4.1 Phân lớp

```mermaid
flowchart TB
  R[Router - app/api/*.py<br/>xác thực, kiểm tra quyền, validate request] --> S[Service - app/services/khu_vuc/*<br/>quy tắc nghiệp vụ]
  S --> P[Repository - services/khu_vuc/repository.py<br/>SQL text + tham số]
  P --> D[(PostgreSQL)]
  R --> C[core/*<br/>config, security, access, permissions]
  S --> A[services/audit.py<br/>ghi audit chuỗi băm]
```

| Thư mục | Nội dung |
|---|---|
| `app/main.py` | Tạo app, CORS, giới hạn body `/v1/public/`, handler lỗi, `/health`, `/health/ready`, khởi động thread nền |
| `app/api/` | ~30 router theo khu vực: `positions`, `criteria`, `applications`, `assessments`, `shortlist`, `interviews`, `scorecards`, `talent_pool`, `public_intake`, `partner_intake`, `mailbox`, `retention`, `admin`, `analytics`, `quality`… |
| `app/core/` | `config.py` (146 biến môi trường), `security.py` (xác thực token), `access.py` + `permissions.py` (phân quyền), `exceptions.py`, `logging.py`, `body_limit.py` |
| `app/services/` | `positions/`, `criteria/`, `applications/`, `intake/` (đọc file, OCR, che PII, trùng lặp, Gmail, cổng công khai), `matching/`, `candidates/` (thư, phỏng vấn, Talent Pool), `retention/`, `accounts/`, `ai/`, `quality/`, `rubric_library/` |
| `app/workers/` | `processing/` (worker CV theo từng bước), `retention_scheduler.py`, `mail_listener.py` |
| `app/schemas/` | Model Pydantic cho request/response (sinh OpenAPI và kiểu TypeScript) |
| `app/db/database.py` | Engine SQLAlchemy, `SessionLocal` |

Quy ước: endpoint viết `def` đồng bộ (FastAPI chạy trong threadpool), trừ endpoint gọi LLM trực tiếp là `async def`.
Không dùng ORM model; truy vấn là SQL thuần có tham số.

### 4.2 Worker và hàng đợi

```mermaid
sequenceDiagram
  participant HR as HR / Kênh nhận CV
  participant API as API
  participant Q as operations (bảng)
  participant W as Worker thread
  participant ST as Storage
  participant AI as LLM

  HR->>API: Tải CV
  API->>ST: Lưu file gốc
  API->>Q: INSERT CV_PROCESSING (PENDING)
  loop poll
    W->>Q: Nhận job + advisory lock + worker_token
  end
  W->>ST: Đọc file, OCR khi cần
  W->>W: Che PII, trích profile, phát hiện trùng
  W->>ST: Lưu text đã che
  alt Vị trí đã có tiêu chí APPROVED
    W->>AI: JD–CV matching (text đã che)
    W->>Q: Kiểm tra còn là chủ job (fencing) rồi commit
    W->>W: Tạo snapshot xếp hạng
  end
  W->>Q: COMPLETED / lỗi
```

| Capability | Việc làm |
|---|---|
| `CV_PROCESSING` | Đọc file, OCR, che PII, lưu text, trích profile, phát hiện trùng; nếu có tiêu chí đã duyệt thì đánh giá và xếp hạng luôn |
| `ASSESSMENT` | Đánh giá lại các hồ sơ theo bộ tiêu chí đã duyệt |
| `RANKING` | Tạo snapshot xếp hạng cho vị trí |
| `TALENT_POOL_SCAN` | Chấm hồ sơ trong Talent Pool cho một vị trí (chỉ rule) |

Đảm bảo an toàn:

- Advisory lock PostgreSQL theo session; job chỉ được nhận lại khi lock cũ giải phóng (session chết), không dựa vào heartbeat.
- **Fencing**: trước khi commit, worker kiểm tra `worker_token` vẫn là của mình.
- Mỗi vị trí chỉ một tác vụ xử lý chạy cùng lúc.
- Gọi model là **at-least-once** (job có thể chạy lại sau sự cố).

### 4.3 Đánh giá và xếp hạng (JD–CV matching)

JD–CV matching (đánh giá CV theo từng tiêu chí, tính điểm, xếp hạng) do bên **AI Core** phụ trách; tài liệu này chỉ ghi các endpoint HRApp dùng.

| Endpoint | Dùng để làm gì |
|---|---|
| `POST /v1/assessments/run/{position_id}` | Chạy đánh giá các hồ sơ của vị trí theo bộ tiêu chí đã duyệt, rồi làm mới xếp hạng (chạy nền) |
| `POST /v1/assessments/ranking/generate/{position_id}` | Tạo lại snapshot xếp hạng cho vị trí |
| `GET /v1/assessments/ranking/latest/{position_id}` | Lấy bảng xếp hạng mới nhất của vị trí |
| `GET /v1/assessments/{assessment_id}` | Xem kết quả đánh giá một hồ sơ (từng tiêu chí, kèm trích dẫn) |
| `POST /v1/assessments/results/{result_id}/signoff` | HR xác nhận / phản bác kết quả một tiêu chí |
| `GET /v1/assessments/applications/{application_id}/signoffs` | Xem các xác nhận của HR cho một hồ sơ |

## 5. Kiến trúc frontend

| Thư mục | Nội dung |
|---|---|
| `src/app/` | 35 trang theo App Router. Trang lớn tách `hooks/` (dữ liệu, polling) và `_components/` (giao diện) cạnh `page.tsx` |
| `src/app/v1/[...path]/route.ts` | Proxy API cùng origin |
| `src/components/` | Thành phần dùng chung: `layout/` (Sidebar, khung trang), `common/` (ConfirmProvider…), `positions/`, `candidates/`, `public/`, `workflow/` |
| `src/lib/api/` | Client API, mỗi khu vực một file; `client.ts` (axios, gắn token, chuẩn hóa lỗi) |
| `src/types/api.gen.ts` | Kiểu TypeScript sinh từ OpenAPI của backend; CI kiểm tra không lệch |
| `src/hooks/` | `useAsync` và hook dùng chung |
| `src/i18n/` | Việt (khóa gốc) – Anh (`en.json`); `serverMessages.ts` dịch lỗi backend |
| `src/lib/theme.ts` | Theme MUI, token màu |

Nhóm trang chính:

| Nhóm | Đường dẫn |
|---|---|
| Vị trí | `/positions`, `/positions/[id]`, `/positions/[id]/applicants`, `/positions/[id]/applicants/[applicantId]`, `/positions/[id]/compare`, `/positions/[id]/talent-pool` |
| Làm việc hằng ngày | `/dashboard`, `/shortlist`, `/interviews`, `/mail-triage`, `/talent-pool`, `/email-templates`, `/rubric-library` |
| Báo cáo và chất lượng | `/reports`, `/reports/ai-quality`, `/quality` |
| Quản trị | `/admin`, `/admin/users`, `/admin/departments`, `/admin/mailbox`, `/admin/audit`, `/retention` |
| Tài khoản | `/` (đăng nhập), `/register`, `/verify-email`, `/forgot-password`, `/reset-password`, `/change-password`, `/login-help`, `/bootstrap`, `/admin-recovery` |
| Ứng viên (công khai) | `/apply`, `/apply/account`, `/apply/withdraw` |

## 6. Xác thực

| | `AUTH_BACKEND=supabase` (mặc định) | `AUTH_BACKEND=local` |
|---|---|---|
| Cấp token | Supabase Auth | Backend (`services/accounts/local_auth.py`), mật khẩu băm scrypt |
| Kiểm tra token | JWKS từ `SUPABASE_URL` (ES256/RS256) hoặc HS256 bằng `SUPABASE_JWT_SECRET` | HS256 bằng `SUPABASE_JWT_SECRET` (≥ 32 ký tự) |
| Dùng khi | Có project Supabase | PostgreSQL thường, chạy trên máy hoặc máy chủ riêng |

Sau khi token hợp lệ: tài khoản phải `ACTIVE`, token phải cấp sau `tokens_valid_after` (đổi mật khẩu thu hồi phiên cũ), và không còn mật khẩu tạm.
Ứng viên dùng phiên riêng (đăng nhập Google, bảng `candidate_sessions`), tách hẳn khỏi tài khoản nội bộ.

## 7. Triển khai

```mermaid
flowchart LR
  U([Người dùng]) -->|HTTPS| NG[nginx<br/>TLS, X-Forwarded-For,<br/>client_max_body_size]
  NG --> FE[frontend :3000]
  FE -->|API_INTERNAL_URL| BE[backend :8000<br/>API + worker]
  BE --> PG[(PostgreSQL<br/>Supabase hoặc tự quản)]
  BE --> VOL[(volume cv_storage)]
  BE -.-> CLAM[ClamAV]
  BE -.-> LLMS[LLM nội bộ]
```

- `docker-compose.yml`: hai service `backend`, `frontend`, volume `cv_storage`; cổng chỉ bind `127.0.0.1` mặc định.
- `docker-compose.vps.yml`: thêm CA của PostgreSQL (TLS tới DB).
- Hướng dẫn VPS (nginx, HTTPS, bootstrap): `doc/VPS_DEPLOYMENT.md`, `doc/VPS_DEPLOYMENT_NO_DOCKER.md`. Chi tiết ở [07_TRIEN_KHAI_VAN_HANH.md](07_TRIEN_KHAI_VAN_HANH.md).

## 8. Quyết định kiến trúc chính

| # | Quyết định | Lý do | Hệ quả |
|---|---|---|---|
| ADR 0002 | Che PII trước khi gọi model; danh tính trích cục bộ | Giảm rủi ro lộ dữ liệu cá nhân | Che PII là best effort, cần model nội bộ cho dữ liệu thật |
| ADR 0003 | Thu đồng ý khi nộp hồ sơ, không gửi email xin đồng ý | Đơn giản, không tạo luồng liên lạc mới | Hồ sơ HR tự tải lên không tự vào Talent Pool |
| ADR 0004 | AI chỉ gợi ý, con người quyết định | Trách nhiệm pháp lý, độ tin cậy | Không có đường code để AI đổi trạng thái hồ sơ |
| ADR 0005 | Worker trong process API, hàng đợi là bảng PostgreSQL | Đội nhỏ, lưu lượng nhỏ, ít dịch vụ phải vận hành | Khôi phục có thể chậm; cần giám sát ngoài process |

## 9. Hướng mở rộng

- Tách worker ra process riêng khi tải tăng (cần ADR mới; khóa advisory đã cho phép nhiều bản chạy song song).
- Website ứng viên riêng đẩy CV qua `/v1/intake`.
- SSO cho tài khoản nội bộ.
