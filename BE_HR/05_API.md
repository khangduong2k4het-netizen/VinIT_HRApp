# Tài liệu API

Backend cung cấp REST API JSON. Tài liệu đầy đủ (schema request/response) nằm ở:

- **Swagger UI** khi chạy backend với `DEBUG=true`: `http://127.0.0.1:8000/docs` (ReDoc: `/redoc`); tắt khi `DEBUG=false`.
- **File OpenAPI** trong repo: `frontend/openapi.json`, sinh bằng `python backend/scripts/export_openapi.py`; CI kiểm tra file không lệch mã.
- **Kiểu TypeScript** cho frontend: `frontend/src/types/api.gen.ts` (`npm run gen:types`).

Danh sách ở mục 4 được sinh từ `frontend/openapi.json`; phần tóm tắt là tên hàm/mô tả gốc (tiếng Anh) trong mã.

## 1. Quy ước chung

| Mục | Chi tiết |
|---|---|
| Tiền tố | `/v1` (biến `API_V1_PREFIX`); riêng `/health`, `/health/ready` không có tiền tố |
| Gọi từ trình duyệt | Qua proxy cùng origin của Next.js: `https://<frontend>/v1/...` → backend. Backend không cần lộ ra Internet |
| Định dạng | JSON; tải file dùng `multipart/form-data` |
| Xác thực nội bộ | `Authorization: Bearer <access_token>` (token từ `POST /v1/auth/login` ở chế độ local, hoặc từ Supabase Auth) |
| Ứng viên | Phiên ứng viên qua cookie sau đăng nhập Google (`/v1/public/candidate/*`) |
| Website đối tác | Header `X-Intake-Key: <khóa>` cho `/v1/intake/*` |
| Ngày giờ | ISO 8601 có múi giờ |
| ID | UUID |

## 2. Lỗi

Lỗi trả dạng:

```json
{ "detail": "Thông điệp cho người dùng (tiếng Việt hoặc tiếng Anh)", "code": "TUY_CHON" }
```

| Mã | Khi nào |
|---|---|
| 400 | Dữ liệu không hợp lệ theo nghiệp vụ (ví dụ trọng số không đủ 100%) |
| 401 | Thiếu / sai / hết hạn token |
| 403 | Không có quyền trên vị trí hoặc hành động; tài khoản chưa đổi mật khẩu tạm |
| 404 | Không tìm thấy, hoặc không được phép biết đối tượng tồn tại |
| 409 | Xung đột trạng thái: chuyển trạng thái không hợp lệ, tiêu chí đã khóa, phiên bản thông báo đồng ý sai, vị trí đang có tác vụ chạy |
| 413 | Body quá lớn (`/v1/public/*` bị chặn trước khi đọc nội dung) |
| 422 | Request sai schema; chỉ trả câu chung, không lặp lại dữ liệu đã gửi |
| 429 | Vượt giới hạn tần suất (cổng công khai, đăng nhập sai nhiều lần, khôi phục Admin) |
| 503 | `/health/ready` khi không nối được DB; kênh nhận CV khi chưa cấu hình quét mã độc |

## 3. Luồng gọi API điển hình

```mermaid
sequenceDiagram
  participant FE as Frontend
  participant API as Backend
  FE->>API: POST /v1/auth/login
  API-->>FE: access_token
  FE->>API: POST /v1/positions (tạo vị trí + JD)
  FE->>API: POST /v1/criteria/generate/{position_id}
  FE->>API: PATCH /v1/criteria/{id}/items/{criterion_id} (HR chỉnh)
  FE->>API: POST /v1/criteria/{id}/approve (HR, rồi HM)
  FE->>API: POST /v1/applications/upload-batch/{position_id}
  API-->>FE: operation_id
  loop đến khi xong
    FE->>API: GET /v1/operations/{operation_id}
  end
  FE->>API: GET /v1/assessments/ranking/latest/{position_id}
  FE->>API: PATCH /v1/applications/{id}/status
```

Tác vụ dài (xử lý CV, đánh giá, quét Talent Pool) trả `operation_id`; frontend poll `GET /v1/operations/{operation_id}`
hoặc `GET /v1/operations/position/{position_id}/active`.

## 4. Danh sách endpoint

| Nhóm | Số endpoint | Quyền chung |
|---|---|---|
| Kiểm tra sức khỏe | 2 | Không cần đăng nhập |
| Xác thực và tài khoản cá nhân | 11 | Một số công khai (đăng nhập, quên mật khẩu, bootstrap) |
| Quản trị tài khoản | 9 | ADMIN |
| Khôi phục Admin | 4 | Công khai, có khóa/mã và giới hạn số lần sai |
| Người dùng | 1 | HR (danh sách người dùng để gán vào vị trí) |
| Phòng ban | 4 | ADMIN sửa; người dùng đăng nhập xem danh sách đang hoạt động |
| Vị trí và JD | 14 | HR theo vị trí; ADMIN/HR_LEAD toàn cục |
| Tiêu chí đánh giá | 14 | HR theo vị trí; HM cho bước duyệt chuyên môn |
| Thư viện rubric | 15 | HR, HR Lead |
| Hồ sơ và CV | 9 | HR theo vị trí; HM chỉ hồ sơ được chia sẻ |
| Chi tiết ứng viên | 4 | HR theo vị trí |
| Xác nhận bằng chứng | 2 | HR theo vị trí |
| Trùng lặp giữa các vị trí | 3 | HR theo vị trí |
| Đánh giá và xếp hạng | 4 | HR theo vị trí |
| Tác vụ nền | 2 | Người tạo tác vụ / HR theo vị trí |
| So sánh và xuất ứng viên | 2 | HR theo vị trí |
| Chia sẻ shortlist | 7 | HR tạo/thu hồi; HM xem và phản hồi |
| Scorecard | 6 | HM chấm; HR mở lại |
| Phỏng vấn | 6 | HR theo vị trí |
| Thư ứng viên | 9 | HR theo vị trí; ADMIN/HR Lead sửa mẫu |
| Talent Pool | 10 | HR theo vị trí |
| Cổng ứng tuyển công khai | 5 | Công khai; rate limit, consent, ClamAV |
| Tài khoản ứng viên (Google) | 8 | Phiên ứng viên |
| API cho website ứng viên | 3 | Header `X-Intake-Key` |
| Hộp thư Gmail nhận CV | 11 | ADMIN kết nối; HR xử lý thư |
| Dashboard | 3 | Đăng nhập, theo phạm vi vị trí |
| Báo cáo vận hành và chất lượng AI | 7 | HR theo phạm vi |
| Kiểm định chất lượng | 8 | HR Lead |
| Lưu trữ và xóa dữ liệu | 12 | HR theo vị trí; xác nhận xóa cần quyền riêng |
| Cấu hình AI, audit, giám sát | 14 | ADMIN |

Tổng: **209** endpoint.

### 4.1 Kiểm tra sức khỏe

Tag OpenAPI: `Health Check`. Quyền: Không cần đăng nhập.

| Method | Đường dẫn | Tóm tắt |
|---|---|---|
| `GET` | `/health` | Health Check — Liveness probe - returns immediately without checking downstream dependencies. |
| `GET` | `/health/ready` | Readiness Check — Readiness probe - verifies database connectivity. |

### 4.2 Xác thực và tài khoản cá nhân

Tag OpenAPI: `Authentication`. Quyền: Một số công khai (đăng nhập, quên mật khẩu, bootstrap).

| Method | Đường dẫn | Tóm tắt |
|---|---|---|
| `POST` | `/v1/auth/bootstrap` | Bootstrap Admin — Create the first administrator once, with an operator-provided secret. |
| `GET` | `/v1/auth/bootstrap-status` | Bootstrap Status — Expose only whether setup is available, never the setup token or identity. |
| `POST` | `/v1/auth/change-password` | Change Own Password — Reauthenticate the owner before changing their own password. |
| `POST` | `/v1/auth/forgot-password` | Forgot Password — Always answers the same, whether or not the email has an active account. |
| `POST` | `/v1/auth/login` | Login — Login with email/password via an isolated Supabase client, or locally. |
| `GET` | `/v1/auth/me` | Get Current User Info — Get own profile/roles, including whether a temporary password must change. |
| `POST` | `/v1/auth/password-reset-requests` | Request Password Reset — Ask an Admin to allow a password reset. The answer is the same for every email (nothing tells the caller |
| `GET` | `/v1/auth/public-config` | Public Config — What the login page may offer. No secrets. |
| `POST` | `/v1/auth/register` | Register — Self-registration: INACTIVE account without a role until an Admin approves it. |
| `POST` | `/v1/auth/reset-password` | Reset Password — Set a new password with a one-time token from the reset link. |
| `POST` | `/v1/auth/verify-email` | Verify Email — Confirm the address of a self-registered account; it then waits for Admin approval. |

### 4.3 Quản trị tài khoản

Tag OpenAPI: `Admin Accounts`. Quyền: ADMIN.

| Method | Đường dẫn | Tóm tắt |
|---|---|---|
| `GET` | `/v1/admin/reset-requests` | List Requests |
| `POST` | `/v1/admin/reset-requests/{request_id}/approve` | Approve Request |
| `POST` | `/v1/admin/reset-requests/{request_id}/reject` | Reject Request |
| `POST` | `/v1/admin/reset-requests/{request_id}/resolve` | Resolve Unmatched Request — Close a request that matched no account: 'Đã xử lý' (Admin dealt with the person) or 'Bỏ qua'. |
| `GET` | `/v1/admin/users` | List Managed Users — List account profiles and Auth emails; never return password or tokens. |
| `POST` | `/v1/admin/users` | Create Managed User — Create an Auth identity; the owner must change its temporary password. |
| `GET` | `/v1/admin/users/summary` | Accounts Summary — Counts the Admin screen needs to warn about a single point of failure. |
| `PATCH` | `/v1/admin/users/{user_id}` | Update Managed User — Update profile/status/roles, and revoke matching position assignments. |
| `POST` | `/v1/admin/users/{user_id}/reset-password` | Reset Managed User Password — Give a member a new temporary password and revoke earlier sessions. |

### 4.4 Khôi phục Admin

Tag OpenAPI: `Admin Recovery`. Quyền: Công khai, có khóa/mã và giới hạn số lần sai.

| Method | Đường dẫn | Tóm tắt |
|---|---|---|
| `POST` | `/v1/auth/recovery/admins` | List Admins — The Admin accounts (so nobody has to remember an email). Requires the recovery key. |
| `POST` | `/v1/auth/recovery/email-code` | Send Email Code — Step 1 of the email path: the Admin types their email. The answer is the same for every email; only an |
| `POST` | `/v1/auth/recovery/email-code/reset` | Reset With Email Code — Step 2: email + the code from the mail + new password. Every failure gives the same answer. |
| `POST` | `/v1/auth/recovery/reset` | Reset Admin — Set a new password for one ACTIVE Admin, revoke their sessions and clear a temporary lock. |

### 4.5 Người dùng

Tag OpenAPI: `Users`. Quyền: HR (danh sách người dùng để gán vào vị trí).

| Method | Đường dẫn | Tóm tắt |
|---|---|---|
| `GET` | `/v1/users` | List Users — Search active basic profiles, optionally restricted to a visible position. |

### 4.6 Phòng ban

Tag OpenAPI: `Departments`. Quyền: ADMIN sửa; người dùng đăng nhập xem danh sách đang hoạt động.

| Method | Đường dẫn | Tóm tắt |
|---|---|---|
| `GET` | `/v1/departments` | List Departments — List departments for dropdowns; inactive rows are Admin-only. |
| `POST` | `/v1/departments` | Create Department |
| `PATCH` | `/v1/departments/{department_id}` | Update Department |
| `DELETE` | `/v1/departments/{department_id}` | Delete Department |

### 4.7 Vị trí và JD

Tag OpenAPI: `Positions`. Quyền: HR theo vị trí; ADMIN/HR_LEAD toàn cục.

| Method | Đường dẫn | Tóm tắt |
|---|---|---|
| `GET` | `/v1/positions` | List Positions — List only positions assigned to the user or shared with them. |
| `POST` | `/v1/positions` | Create Position — Create the position, JD and assignments atomically. |
| `POST` | `/v1/positions/jd-import` | Import Jd From Url — Fetch a public job-posting page and return a JD draft for HR to review. |
| `GET` | `/v1/positions/{position_id}` | Get Position — Get details for a position visible to the current user. |
| `PATCH` | `/v1/positions/{position_id}` | Update Position — Update a position and record its status change in the same transaction. |
| `DELETE` | `/v1/positions/{position_id}/jd-flag` | Remove Jd Flag — HR Lead / Admin take the JD flag off. |
| `POST` | `/v1/positions/{position_id}/jd-flag/acknowledge` | Acknowledge Jd Flag — The owner has seen the JD HR Lead edited. |
| `POST` | `/v1/positions/{position_id}/jd-flag/request` | Request Jd Change — HR Lead / Admin ask the owner to change the JD; cleared when a new JD version is saved. |
| `GET` | `/v1/positions/{position_id}/jd-versions` | List Jd Versions — All immutable JD versions for users assigned to the position. |
| `POST` | `/v1/positions/{position_id}/jd-versions` | Create Jd Version — Save an immutable version with optimistic concurrency and audit history. |
| `GET` | `/v1/positions/{position_id}/jd-versions/{jd_version_id}` | Get Jd Version — Read one immutable JD version (F-11). |
| `PUT` | `/v1/positions/{position_id}/owner` | Change Position Owner — HR Lead / Admin hand the position to another HR Recruiter. |
| `GET` | `/v1/positions/{position_id}/status-events` | List Position Status Events — Open/Paused/Closed history of a position, oldest first. |
| `GET` | `/v1/positions/{position_id}/workspace` | Get Position Workspace — Workspace summary, workflow stepper and next action for one position. |

### 4.8 Tiêu chí đánh giá

Tag OpenAPI: `Criteria & Rubric`. Quyền: HR theo vị trí; HM cho bước duyệt chuyên môn.

| Method | Đường dẫn | Tóm tắt |
|---|---|---|
| `POST` | `/v1/criteria/generate/{position_id}` | Generate Criteria From Jd — Generate a draft only; HR and HM still have to approve it. |
| `POST` | `/v1/criteria/position/{position_id}/apply-template` | Apply Template To Position — Clone a published template into a criteria DRAFT (D-04: never auto-approved). |
| `GET` | `/v1/criteria/position/{position_id}/approved` | Get Latest Approved Criteria |
| `GET` | `/v1/criteria/position/{position_id}/template-matches` | List Template Matches — Published templates, those matching the position's job family/level first. |
| `GET` | `/v1/criteria/position/{position_id}/versions` | List Criteria Versions |
| `GET` | `/v1/criteria/{criteria_version_id}` | Get Criteria Version |
| `GET` | `/v1/criteria/{criteria_version_id}/approval-events` | List Approval Events |
| `POST` | `/v1/criteria/{criteria_version_id}/approve` | Approve Criteria — Record HR/HM decisions atomically, plus the direct path (Admin/HR Lead, or the assigned HR who accepts responsibility). |
| `POST` | `/v1/criteria/{criteria_version_id}/items` | Create Criterion — Add a criterion to a draft rubric when the AI proposal is incomplete. |
| `PATCH` | `/v1/criteria/{criteria_version_id}/items/weights` | Update Criterion Weights — Replace all draft item weights atomically; each present group totals 100. |
| `PATCH` | `/v1/criteria/{criteria_version_id}/items/{criterion_id}` | Update Criterion — HR may revise a draft; approved and pending versions are immutable. |
| `DELETE` | `/v1/criteria/{criteria_version_id}/items/{criterion_id}` | Delete Criterion — Remove an unwanted AI-proposed criterion from a draft rubric. |
| `POST` | `/v1/criteria/{criteria_version_id}/new-version` | Create New Criteria Version — Copy an approved or rejected rubric into a new HR draft for the latest JD. |
| `PATCH` | `/v1/criteria/{criteria_version_id}/weights` | Update Criteria Weights — Edit group weights only on a draft; the approved version remains immutable. |

### 4.9 Thư viện rubric

Tag OpenAPI: `Rubric Library`. Quyền: HR, HR Lead.

| Method | Đường dẫn | Tóm tắt |
|---|---|---|
| `GET` | `/v1/rubric-library/families` | List Families |
| `POST` | `/v1/rubric-library/families` | Create Family |
| `PATCH` | `/v1/rubric-library/families/{job_family_id}` | Update Family — Families are never hard-deleted; deactivate them instead. The code is immutable. |
| `PATCH` | `/v1/rubric-library/template-items/{item_id}` | Update Template Item |
| `DELETE` | `/v1/rubric-library/template-items/{item_id}` | Delete Template Item |
| `GET` | `/v1/rubric-library/template-versions/{version_id}` | Get Template Version |
| `PATCH` | `/v1/rubric-library/template-versions/{version_id}` | Update Template Version |
| `POST` | `/v1/rubric-library/template-versions/{version_id}/archive` | Archive Template Version — HR Lead retires a published version or discards a draft. Criteria cloned earlier are unaffected. |
| `POST` | `/v1/rubric-library/template-versions/{version_id}/items` | Add Template Item |
| `POST` | `/v1/rubric-library/template-versions/{version_id}/publish` | Publish Template Version — HR Lead publishes a draft; the previously published version is archived atomically. |
| `GET` | `/v1/rubric-library/templates` | List Templates |
| `POST` | `/v1/rubric-library/templates` | Create Template — Create a template with an empty version 1 draft. |
| `POST` | `/v1/rubric-library/templates/from-criteria` | Create Template From Criteria — Save a position's APPROVED criteria as a template DRAFT (a new template, or the next draft of one). |
| `GET` | `/v1/rubric-library/templates/{template_id}` | Get Template |
| `POST` | `/v1/rubric-library/templates/{template_id}/versions` | Create Template Version — New draft copied from a source version (default: the published one, else the latest). |

### 4.10 Hồ sơ và CV

Tag OpenAPI: `Applications & CVs`. Quyền: HR theo vị trí; HM chỉ hồ sơ được chia sẻ.

| Method | Đường dẫn | Tóm tắt |
|---|---|---|
| `GET` | `/v1/applications` | List Applications — List applications only for HR assigned to the position. |
| `POST` | `/v1/applications/upload-batch/{position_id}` | Create Cv Batch — Save the batch transactionally; the worker cannot see it until commit. |
| `GET` | `/v1/applications/{application_id}` | Get Application — Get a visible application's latest completed assessment and authorized evidence. |
| `GET` | `/v1/applications/{application_id}/cv-download-url` | Get Cv Signed Url — Give authorized users a short-lived URL or a local authenticated file path. |
| `GET` | `/v1/applications/{application_id}/cv-file` | Serve Cv File — Serve an authorized local CV without exposing its filesystem path. |
| `GET` | `/v1/applications/{application_id}/override-check` | Check Status Override — F2.03: tell the UI whether a status change would contradict the AI, so |
| `POST` | `/v1/applications/{application_id}/reprocess` | Reprocess Application Cv — Queue one failed CV document for extraction/profile/assessment again. |
| `PATCH` | `/v1/applications/{application_id}/status` | Update Application Status — Record an HR decision and its reason together with the audit event. |
| `GET` | `/v1/applications/{application_id}/status-events` | List Application Status Events — Recruiter-only decision history, including reasons and notes. |

### 4.11 Chi tiết ứng viên

Tag OpenAPI: `Candidate details`. Quyền: HR theo vị trí.

| Method | Đường dẫn | Tóm tắt |
|---|---|---|
| `GET` | `/v1/applications/{application_id}/private-notes` | List Private Notes |
| `POST` | `/v1/applications/{application_id}/private-notes` | Add Private Note |
| `GET` | `/v1/applications/{application_id}/profile` | Get Profile |
| `PUT` | `/v1/applications/{application_id}/profile` | Update Profile |

### 4.12 Xác nhận bằng chứng

Tag OpenAPI: `Evidence Sign-Off`. Quyền: HR theo vị trí.

| Method | Đường dẫn | Tóm tắt |
|---|---|---|
| `GET` | `/v1/assessments/applications/{application_id}/signoffs` | List Application Evidence Signoffs — Return latest HR evidence sign-off per criterion result_id for an application. |
| `POST` | `/v1/assessments/results/{result_id}/signoff` | Create Evidence Signoff — Record an append-only HR verdict (CONFIRMED / DISPUTED) on one criterion result. |

### 4.13 Trùng lặp giữa các vị trí

Tag OpenAPI: `Cross-position Duplicates`. Quyền: HR theo vị trí.

| Method | Đường dẫn | Tóm tắt |
|---|---|---|
| `GET` | `/v1/cross-duplicates/applications/{application_id}` | List Warnings |
| `POST` | `/v1/cross-duplicates/applications/{application_id}/scan` | Scan |
| `POST` | `/v1/cross-duplicates/signals/{signal_id}/review` | Review |

### 4.14 Đánh giá và xếp hạng

Tag OpenAPI: `AI Assessment & Ranking`. Quyền: HR theo vị trí.

| Method | Đường dẫn | Tóm tắt |
|---|---|---|
| `POST` | `/v1/assessments/ranking/generate/{position_id}` | Generate Ranking |
| `GET` | `/v1/assessments/ranking/latest/{position_id}` | Get Latest Ranking |
| `POST` | `/v1/assessments/run/{position_id}` | Run Assessment For Position — Assess eligible applications and then refresh ranking for this position. |
| `GET` | `/v1/assessments/{assessment_id}` | Get Assessment |

### 4.15 Tác vụ nền

Tag OpenAPI: `Async Operations`. Quyền: Người tạo tác vụ / HR theo vị trí.

| Method | Đường dẫn | Tóm tắt |
|---|---|---|
| `GET` | `/v1/operations/position/{position_id}/active` | Get Active Position Operation — Resume polling an operation after navigation or a page refresh. |
| `GET` | `/v1/operations/{operation_id}` | Get Operation Status — Return progress only while the caller retains HR access to the position. |

### 4.16 So sánh và xuất ứng viên

Tag OpenAPI: `Candidate Comparison & Export`. Quyền: HR theo vị trí.

| Method | Đường dẫn | Tóm tắt |
|---|---|---|
| `GET` | `/v1/candidate-reports/positions/{position_id}/comparison` | Compare Candidates |
| `POST` | `/v1/candidate-reports/positions/{position_id}/export` | Export Candidates |

### 4.17 Chia sẻ shortlist

Tag OpenAPI: `Shortlist Sharing`. Quyền: HR tạo/thu hồi; HM xem và phản hồi.

| Method | Đường dẫn | Tóm tắt |
|---|---|---|
| `GET` | `/v1/shortlist/potential-recipients/{position_id}` | Get Potential Recipients — Only active Hiring Managers assigned to this position can receive a share. |
| `POST` | `/v1/shortlist/share` | Create Shortlist Share |
| `GET` | `/v1/shortlist/shared-with-me` | Get Shortlists Shared With Me — Inbox for recipients and shares managed by HR responsible for the position. |
| `GET` | `/v1/shortlist/shortlisted-applications/{position_id}` | List Shortlisted Applications |
| `GET` | `/v1/shortlist/{share_id}` | Get Shortlist Detail |
| `POST` | `/v1/shortlist/{share_id}/feedback` | Add Shortlist Feedback |
| `POST` | `/v1/shortlist/{share_id}/revoke` | Revoke Shortlist |

### 4.18 Scorecard

Tag OpenAPI: `Shortlist Scorecards`. Quyền: HM chấm; HR mở lại.

| Method | Đường dẫn | Tóm tắt |
|---|---|---|
| `GET` | `/v1/shortlist/my-scorecards` | List My Scorecards — Reviewer inbox: scorecards assigned to me on active shares I can still access. |
| `GET` | `/v1/shortlist/scorecards/{scorecard_id}` | Get Scorecard |
| `PATCH` | `/v1/shortlist/scorecards/{scorecard_id}` | Save Scorecard Draft — The reviewing HM saves ratings/comments; allowed until submission. |
| `POST` | `/v1/shortlist/scorecards/{scorecard_id}/reopen` | Reopen Scorecard — HR responsible for the position (or HR Lead/Admin) reopens a submitted scorecard with a reason. |
| `POST` | `/v1/shortlist/scorecards/{scorecard_id}/submit` | Submit Scorecard — Validate completeness (D-07) and lock the scorecard. |
| `GET` | `/v1/shortlist/{share_id}/scorecard-summary` | Scorecard Summary — Progress and recommendations for one share (HR responsible, HR Lead/Admin, or the reviewing HM). |

### 4.19 Phỏng vấn

Tag OpenAPI: `Interview Coordination`. Quyền: HR theo vị trí.

| Method | Đường dẫn | Tóm tắt |
|---|---|---|
| `GET` | `/v1/interviews/applications/{application_id}` | List For Application — All interview rounds for one application, plus the AI Interview Prep Brief and panelist options. |
| `POST` | `/v1/interviews/applications/{application_id}` | Schedule Interview — Schedule an interview round with automatic panelist conflict checking. |
| `GET` | `/v1/interviews/my-schedule` | My Schedule — Weekly interview schedule scoped strictly to sessions the user participates in or manages. |
| `PATCH` | `/v1/interviews/{session_id}` | Update Interview — Reschedule, update status (COMPLETED/CANCELLED/NO_SHOW), or change panelists. |
| `GET` | `/v1/interviews/{session_id}/calendar.ics` | Download Ics — Download an RFC 5545 .ics calendar file for Outlook / Google Calendar import. |
| `PUT` | `/v1/interviews/{session_id}/question-notes` | Update Question Notes — Save the interview question sheet. Only HR who manage the position may edit it. |

### 4.20 Thư ứng viên

Tag OpenAPI: `Candidate Emails`. Quyền: HR theo vị trí; ADMIN/HR Lead sửa mẫu.

| Method | Đường dẫn | Tóm tắt |
|---|---|---|
| `GET` | `/v1/candidate-emails/applications/{application_id}` | Application Emails — Sender details and the message history of one application (HR of the position). |
| `POST` | `/v1/candidate-emails/applications/{application_id}/compose` | Compose — A prefilled message for HR to review. Nothing is saved or sent. |
| `POST` | `/v1/candidate-emails/applications/{application_id}/emails` | Create Email — Save HR's reviewed message as a draft, or record/send it right away. |
| `PUT` | `/v1/candidate-emails/emails/{email_id}` | Update Draft |
| `POST` | `/v1/candidate-emails/emails/{email_id}/cancel` | Cancel Draft |
| `POST` | `/v1/candidate-emails/emails/{email_id}/retry` | Retry Failed Email — Retry sending an email whose previous SMTP delivery failed. |
| `POST` | `/v1/candidate-emails/emails/{email_id}/send` | Send Draft |
| `GET` | `/v1/candidate-emails/templates` | List Templates |
| `PUT` | `/v1/candidate-emails/templates/{template_code}` | Update Template |

### 4.21 Talent Pool

Tag OpenAPI: `Talent Pool`. Quyền: HR theo vị trí.

| Method | Đường dẫn | Tóm tắt |
|---|---|---|
| `GET` | `/v1/talent-pool/applications/{application_id}` | Pool State |
| `POST` | `/v1/talent-pool/applications/{application_id}/mark` | Mark |
| `DELETE` | `/v1/talent-pool/applications/{application_id}/mark` | Unmark |
| `POST` | `/v1/talent-pool/applications/{application_id}/withdraw-consent` | Withdraw Consent — HR records a candidate's written request. Scanning stops at once; deletion follows the retention queue. |
| `GET` | `/v1/talent-pool/marks` | List Marks — Pool applications whose source position the caller handles as HR (all for HR Lead/Admin). No CV content. |
| `POST` | `/v1/talent-pool/positions/{position_id}/scan` | Scan Position — Queue a rules-only scan of the eligible pool; the worker scores it in the background. |
| `GET` | `/v1/talent-pool/positions/{position_id}/scans` | List Scans |
| `GET` | `/v1/talent-pool/scans/{scan_id}` | Get Scan — Ranked results that are still eligible now; results that left the pool are removed first. |
| `POST` | `/v1/talent-pool/scans/{scan_id}/results/{application_id}/contact` | Get Scan Contact — Audited contact reveal + suggested email preview after HR marks a pool result as CONTACT. |
| `POST` | `/v1/talent-pool/scans/{scan_id}/results/{application_id}/decision` | Decide — HR records CONTACT / SKIP / LATER. The system never contacts the candidate or creates an application. |

### 4.22 Cổng ứng tuyển công khai

Tag OpenAPI: `Public Application Portal`. Quyền: Công khai; rate limit, consent, ClamAV.

| Method | Đường dẫn | Tóm tắt |
|---|---|---|
| `PUT` | `/v1/positions/{position_id}/public-apply` | Set Public Apply |
| `GET` | `/v1/public/positions` | List Public Positions |
| `GET` | `/v1/public/positions/{position_code}` | Get Public Position — Public posting content and latest JD for one published open position. |
| `POST` | `/v1/public/positions/{position_code}/apply` | Apply |
| `POST` | `/v1/public/talent-pool/withdraw` | Withdraw Talent Pool — Candidate withdraws the Talent Pool consent with the token shown at submission. Always answers alike. |

### 4.23 Tài khoản ứng viên (Google)

Tag OpenAPI: `Candidate Accounts`. Quyền: Phiên ứng viên.

| Method | Đường dẫn | Tóm tắt |
|---|---|---|
| `GET` | `/v1/public/candidate/applications` | My Applications |
| `GET` | `/v1/public/candidate/config` | Candidate Config |
| `GET` | `/v1/public/candidate/google/callback` | Google Callback |
| `GET` | `/v1/public/candidate/google/start` | Google Start |
| `POST` | `/v1/public/candidate/logout` | Logout |
| `GET` | `/v1/public/candidate/me` | Me |
| `DELETE` | `/v1/public/candidate/me` | Delete Account — Erase the account (name, phone, email, sessions). Submitted applications stay with HR under their own |
| `PUT` | `/v1/public/candidate/profile` | Save Profile — Name, phone and consent, asked once after the first Google sign-in (and editable later). |

### 4.24 API cho website ứng viên

Tag OpenAPI: `Partner Candidate Site`. Quyền: Header `X-Intake-Key`.

| Method | Đường dẫn | Tóm tắt |
|---|---|---|
| `GET` | `/v1/intake/positions` | List Positions — Positions HR published, newest first, with the JD and the posting text. |
| `GET` | `/v1/intake/positions/{position_code}` | Get Position |
| `POST` | `/v1/intake/positions/{position_code}/applications` | Submit Application |

### 4.25 Hộp thư Gmail nhận CV

Tag OpenAPI: `Mailbox CV Intake`. Quyền: ADMIN kết nối; HR xử lý thư.

| Method | Đường dẫn | Tóm tắt |
|---|---|---|
| `GET` | `/v1/mailbox/attachments/{attachment_id}/file` | Attachment File — A file waiting for triage, for HR to open before choosing the position. |
| `POST` | `/v1/mailbox/disconnect` | Disconnect |
| `GET` | `/v1/mailbox/gmail/callback` | Gmail Callback — Google sends the browser back here after sign-in; we finish and return to the admin page. |
| `POST` | `/v1/mailbox/gmail/connect` | Gmail Connect — Google sign-in link for the Admin to connect the recruiting Gmail account. |
| `GET` | `/v1/mailbox/intake-address` | Get Intake Address — The address candidates can send a CV to for this position, if a mailbox is connected. |
| `GET` | `/v1/mailbox/messages` | List Messages |
| `POST` | `/v1/mailbox/messages/{message_id}/assign` | Assign — HR picks the position for a CV HRA could not place; the application is created like any email CV. |
| `POST` | `/v1/mailbox/messages/{message_id}/ignore` | Ignore — Not a CV, spam, or not for any open position: delete the kept files. |
| `POST` | `/v1/mailbox/messages/{message_id}/retry` | Retry Message — Retry processing a FAILED message (e.g. after transient scanner or Gmail error). |
| `GET` | `/v1/mailbox/status` | Mailbox Status |
| `POST` | `/v1/mailbox/sync` | Sync Now — Read new mail now instead of waiting for the next notification. |

### 4.26 Dashboard

Tag OpenAPI: `Dashboard & Reporting`. Quyền: Đăng nhập, theo phạm vi vị trí.

| Method | Đường dẫn | Tóm tắt |
|---|---|---|
| `GET` | `/v1/dashboard/position/{position_id}` | Get Position Dashboard — Statistics for one visible position, using the same application-level scope. |
| `GET` | `/v1/dashboard/summary` | Get Dashboard Summary — Dashboard for the current user's active position assignments and shares. |
| `GET` | `/v1/dashboard/work-queue` | Get Work Queue — Role-scoped work items with deep links into each position workspace. |

### 4.27 Báo cáo vận hành và chất lượng AI

Tag OpenAPI: `Operational Analytics`. Quyền: HR theo phạm vi.

| Method | Đường dẫn | Tóm tắt |
|---|---|---|
| `GET` | `/v1/analytics/operations` | Operations Report — HR Lead/Admin see every position; HR recruiters only positions they handle. |
| `GET` | `/v1/analytics/quality/breakdown` | Quality Breakdown Report |
| `GET` | `/v1/analytics/quality/evidence-calibration` | Quality Evidence Calibration — Closed-loop HR evidence verification calibration metrics (aggregates only). |
| `GET` | `/v1/analytics/quality/golden-set/export` | Export Quality Golden Set — P3-2 §5: export anonymized QA/override golden set (HR Lead or Admin only). Audited. |
| `GET` | `/v1/analytics/quality/markers` | Quality Markers |
| `POST` | `/v1/analytics/quality/markers` | Create Quality Marker |
| `GET` | `/v1/analytics/quality/trends` | Quality Trends Report |

### 4.28 Kiểm định chất lượng

Tag OpenAPI: `Quality Inspection`. Quyền: HR Lead.

| Method | Đường dẫn | Tóm tắt |
|---|---|---|
| `GET` | `/v1/quality/inspections` | Queue |
| `GET` | `/v1/quality/inspections/{inspection_id}` | Detail |
| `POST` | `/v1/quality/inspections/{inspection_id}/claim` | Claim |
| `GET` | `/v1/quality/inspections/{inspection_id}/feedback` | Feedback — Explicit, audited handoff to engineering; never sends feedback externally. |
| `GET` | `/v1/quality/inspections/{inspection_id}/source` | Source |
| `POST` | `/v1/quality/inspections/{inspection_id}/submit` | Submit |
| `GET` | `/v1/quality/inspections/{inspection_id}/text` | Extracted Text |
| `POST` | `/v1/quality/positions/{position_id}/sample` | Sample |

### 4.29 Lưu trữ và xóa dữ liệu

Tag OpenAPI: `Retention & Deletion`. Quyền: HR theo vị trí; xác nhận xóa cần quyền riêng.

| Method | Đường dẫn | Tóm tắt |
|---|---|---|
| `POST` | `/v1/retention/cases/{case_id}/cancel` | Cancel Case |
| `POST` | `/v1/retention/cases/{case_id}/confirm` | Confirm Case |
| `POST` | `/v1/retention/cases/{case_id}/execute` | Execute Case |
| `POST` | `/v1/retention/cases/{case_id}/hold` | Hold Case — Retention Exception Hold with a Legal & Privacy approval reference. |
| `POST` | `/v1/retention/cases/{case_id}/purge-otp` | Request Purge Otp — F2.07: send a one-time code before the physical purge of one case. |
| `POST` | `/v1/retention/cases/{case_id}/release-hold` | Release Case Hold |
| `POST` | `/v1/retention/cycle/run` | Run Cycle — Run the retention cycle now (Admin/HR Lead). It never deletes data. |
| `GET` | `/v1/retention/notifications` | List Notifications — In-app reminders (30/15/7 days before due) addressed to the caller. |
| `POST` | `/v1/retention/notifications/{notification_id}/read` | Mark Notification Read |
| `GET` | `/v1/retention/positions/{position_id}/cases` | List Retention Cases |
| `POST` | `/v1/retention/positions/{position_id}/cases/generate` | Generate Cases |
| `GET` | `/v1/retention/queue` | Retention Queue — S-19: retention cases across every position the caller may view. |

### 4.30 Cấu hình AI, audit, giám sát

Tag OpenAPI: `Admin Configuration`. Quyền: ADMIN.

| Method | Đường dẫn | Tóm tắt |
|---|---|---|
| `GET` | `/v1/admin/ai/active-config` | Get Active Ai Config |
| `GET` | `/v1/admin/ai/config` | List Ai Configs |
| `POST` | `/v1/admin/ai/config` | Create Ai Config |
| `POST` | `/v1/admin/ai/config/{config_id}/enable` | Enable Ai Config |
| `GET` | `/v1/admin/ai/options` | Get Ai Options |
| `POST` | `/v1/admin/ai/test-connection` | Test Ai Connection — Test the entered provider values without creating a config version. |
| `GET` | `/v1/admin/audit/events` | List Audit Events — S-20: browse the audit trail (Admin only, like /audit/verify). |
| `GET` | `/v1/admin/audit/verify` | Verify Audit Integrity — Verify the audit hash chain without exposing audit metadata. |
| `GET` | `/v1/admin/langfuse/health` | Get Langfuse Health — Safe Langfuse configuration state; never returns keys or host. |
| `GET` | `/v1/admin/ltr/models` | List Ltr Models — List LTR registry metadata without returning model artifacts. |
| `POST` | `/v1/admin/ltr/models/{model_version}/approve` | Approve Ltr Model |
| `POST` | `/v1/admin/ltr/models/{model_version}/reject` | Reject Ltr Model |
| `GET` | `/v1/admin/semantic/health` | Get Semantic Health — Configured/runtime semantic state for this API/worker process. |
| `GET` | `/v1/admin/worker/health` | Get Worker Health — Queue indicators, not a substitute for external alerting/liveness probes. |

