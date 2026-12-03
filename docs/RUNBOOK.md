# Vận hành (runbook)

Việc thường gặp khi chạy hệ thống và cách xử lý. Lệnh chạy trong `backend/`, dùng `DATABASE_URL` từ môi trường hoặc `backend/.env`.
Nguyên tắc chung: **không sửa tay dữ liệu trong DB** để "cho xong"; dùng giao diện, API hoặc script có ghi audit.
Không dùng CV thật trên môi trường chưa được phê duyệt.

## Kiểm tra nhanh

| Kiểm tra | Cách |
|---|---|
| API còn chạy | `GET /health` (không kiểm tra DB) |
| API nối được DB | `GET /health/ready` (503 nếu không) |
| Hàng đợi và worker | `GET /v1/admin/worker/health` (Admin): số job chờ/đang chạy, heartbeat quá 2 phút, chạy quá 30 phút, lỗi/khôi phục 24 giờ |
| Cấu hình AI đang dùng | Trang **Quản trị AI** (`/admin`) hoặc `GET /v1/admin/ai/active-config` |
| Audit không bị sửa | `GET /v1/admin/audit/verify` (Admin), kỳ vọng `valid=true` |
| Semantic / Langfuse | `GET /v1/admin/semantic/health`, `GET /v1/admin/langfuse/health` |

`/v1/admin/worker/health` **không chứng minh worker còn sống**; cần giám sát process và log từ bên ngoài.

## Khôi phục Admin

Chi tiết từng bước ở `LOCAL_DEV.md` mục 6. Tóm tắt theo thứ tự ưu tiên:

1. **Còn Admin khác đăng nhập được**: Admin đó vào **Quản lý tài khoản** → **Đặt lại mật khẩu** (mật khẩu tạm, phải đổi khi đăng nhập).
   Luôn giữ ít nhất 2 Admin.
2. **Trang khôi phục** `/admin-recovery` (chỉ `AUTH_BACKEND=local`): cần `ADMIN_RECOVERY_KEY` đã đặt sẵn trên máy chủ, hoặc mã một lần gửi qua email
   (cần SMTP). Sai nhiều lần thì bị khóa tạm.
3. **Lệnh trên máy chủ** (cần quyền DB, phương án cuối):

   ```bash
   python scripts/reset_admin_password.py --list-admins
   python scripts/reset_admin_password.py --email <email-admin>
   ```

   Lệnh in mật khẩu tạm **một lần**, thu hồi phiên cũ, mở khóa, ghi audit (actor `operator-cli`). Tài khoản không phải Admin cần thêm `--force`.

Với `AUTH_BACKEND=supabase`, đặt lại mật khẩu trong Supabase Auth.
Nếu `ADMIN_RECOVERY_KEY` bị lộ: đổi giá trị rồi khởi động lại API.

## Worker kẹt hoặc hàng đợi không chạy

Cơ chế khóa, fencing và khôi phục: [ARCHITECTURE.md](ARCHITECTURE.md#worker-xử-lý-cv). Quy trình đầy đủ: `DEPLOYMENT.md` mục "Phục hồi worker và giám sát".

1. Xem `/v1/admin/worker/health` và log API (worker chạy trong process API; `APP_ENV=testing` thì worker không chạy).
2. Kiểm tra process API còn sống, kết nối DB, storage, endpoint AI (lỗi model thường làm job `FAILED`, không kẹt).
3. **Không** tự đổi `operations.status` từ `PROCESSING` về `PENDING`, không dựa riêng vào heartbeat cũ.
4. Nếu process treo: dừng đúng process đó và khởi động lại API. Khi session PostgreSQL cũ đóng, advisory lock được giải phóng và
   worker mới tự nhận lại job (ghi `recovery_count`). DBA chỉ kết thúc đúng session đã xác minh, sau khi được duyệt.
5. Theo dõi job tới trạng thái cuối rồi đối chiếu lô CV, đánh giá, xếp hạng. Lưu ý gọi AI là at-least-once: khôi phục có thể gọi model lại.

## Chạy lại xử lý CV hoặc đánh giá

| Tình huống | Làm gì |
|---|---|
| CV ở trạng thái **cần HR xem lại** (OCR kém, file mã hóa, quá nhiều trang…) | Trang ứng viên → **Xử lý lại CV** (`POST /v1/applications/{id}/reprocess`). Vị trí phải `OPEN` và có tiêu chí đã duyệt |
| Đã đổi tiêu chí, profile ứng viên hoặc cấu hình AI | Trang xếp hạng → **Chạy đánh giá** (`POST /v1/assessments/run/{position_id}`). Hồ sơ có cùng fingerprint dùng lại kết quả, không gọi model |
| Chỉ cần tính lại thứ tự | `POST /v1/assessments/ranking/generate/{position_id}` |
| Job `FAILED` | Đọc lỗi (trang vị trí hoặc log), sửa nguyên nhân (storage, model, quyền, mạng), rồi chạy lại bằng một trong các cách trên |

Mỗi vị trí chỉ có một tác vụ xử lý chạy cùng lúc; các nút bị khóa khi vị trí đang có tác vụ.

## Retention

Quy trình nghiệp vụ: [DOMAIN_FLOWS.md](DOMAIN_FLOWS.md#10-lưu-trữ-và-xóa-dữ-liệu-retention). Chi tiết vận hành và kiểm tra sau migration: `DEPLOYMENT.md` mục Retention.

- **Chu kỳ retention** (tạo case đến hạn, hủy case của vị trí mở lại, gửi nhắc 30/15/7 ngày) **không bao giờ tự xóa dữ liệu**. Chạy bằng một trong hai cách:
  - thread trong API: `RETENTION_SCHEDULER_ENABLED=true` (mỗi `RETENTION_SCHEDULER_INTERVAL_MINUTES` phút);
  - cron: `python scripts/run_retention_cycle.py` (có advisory lock, chạy lại an toàn).
  Admin/HR Lead cũng chạy được một lần từ giao diện (`POST /v1/retention/cycle/run`).
- **Xóa** chỉ xảy ra khi người có quyền xác nhận từng case và nhập OTP. OTP gửi qua email, nên cần SMTP
  (`RETENTION_OTP_DEV_ECHO` chỉ dùng ở development/testing).
- Job xóa `FAILED` (ví dụ storage lỗi): sửa nguyên nhân rồi thực thi lại case qua giao diện; file đã mất được coi là đã xóa. Không đánh dấu hoàn tất bằng SQL.
- Định kỳ gọi `/v1/admin/audit/verify`. Nếu `valid=false`: dừng retention, giữ nguyên hiện trạng, điều tra với DBA.

## Đổi khóa AI và các bí mật khác

| Bí mật | Cách đổi |
|---|---|
| API key của nhà cung cấp OpenAI Compatible nhập trong giao diện | **Quản trị AI** → tạo cấu hình mới với key mới, **Test kết nối**, rồi kích hoạt. Key lưu mã hóa, không hiển thị lại |
| `LLM_API_KEY` (cấu hình mặc định trong môi trường) | Sửa `backend/.env`, khởi động lại API |
| `AI_CONFIG_ENCRYPTION_KEY` | Đổi khóa làm **không giải mã được** các API key đã lưu. Sau khi đổi, nhập lại key cho từng cấu hình trong **Quản trị AI**. `MAILBOX_ENCRYPTION_KEY` (hoặc khóa AI nếu để trống) mã hóa refresh token Gmail: đổi thì phải kết nối lại hộp thư |
| `SUPABASE_JWT_SECRET` (chế độ `local`) | Đổi làm mọi phiên đăng nhập hết hiệu lực; người dùng đăng nhập lại |
| Khóa API của website ứng viên (`/v1/intake`) | `python scripts/intake_clients.py create "<tên>"` tạo khóa mới (in một lần), cập nhật website, rồi `python scripts/intake_clients.py revoke <client_id>` khóa cũ |
| `ADMIN_RECOVERY_KEY` | Đổi giá trị, khởi động lại API |

Kết quả đánh giá cũ không tự chạy lại khi đổi model. Lần chạy sau, cấu hình AI khác tạo fingerprint khác nên có đánh giá mới.

## Dữ liệu thử nghiệm

- Xóa toàn bộ CV trên **môi trường thử nghiệm** (giữ tài khoản, vị trí, JD, tiêu chí):
  `python scripts/purge_test_cv_data.py` (mặc định chỉ in số lượng; thực thi cần `--confirm PURGE_ALL_CV_KEEP_ACCOUNTS`). Không dùng thay cho retention.
- Test backend xóa dữ liệu của DB test: chỉ trỏ `TEST_DATABASE_URL` tới DB tên kết thúc bằng `_test` (xem [CONTRIBUTING.md](CONTRIBUTING.md)).

## Triển khai và cập nhật

- Máy chủ Ubuntu với Docker Compose, nginx, HTTPS: `doc/VPS_DEPLOYMENT.md`.
- Thứ tự áp migration, drain worker trước khi cập nhật, cấu hình AI và egress: `DEPLOYMENT.md`.
- Biến môi trường và các điều kiện kiểm tra khi khởi động: [CONFIG.md](CONFIG.md).
