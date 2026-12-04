# Bảo mật và quyền riêng tư

Hệ thống xử lý CV, tức dữ liệu cá nhân của ứng viên. Tài liệu này tóm tắt các biện pháp đã có trong mã và các khoảng trống còn lại.
Đây không phải đánh giá bảo mật độc lập; trước khi dùng dữ liệu thật cần phê duyệt của bộ phận Bảo mật và Pháp chế.

## 1. Xác thực

| Biện pháp | Chi tiết | Mã |
|---|---|---|
| Hai chế độ | Supabase Auth (JWKS ES256/RS256 hoặc HS256) hoặc `local` (backend tự ký HS256, bí mật ≥ 32 ký tự) | `core/security.py`, `services/accounts/local_auth.py` |
| Mật khẩu | Băm scrypt; mật khẩu tạm bắt buộc đổi khi đăng nhập lần đầu | `local_credentials`, `user_profiles.must_change_password` |
| Chống dò mật khẩu | Đếm lần sai, khóa tạm, trả 429 | `api/auth.py` |
| Thu hồi phiên | Đổi/đặt lại mật khẩu cập nhật `tokens_valid_after`; token cũ bị từ chối | `get_active_user` |
| Trạng thái tài khoản | Chỉ `ACTIVE` mới gọi được API | `get_active_user` |
| Admin đầu tiên | `/bootstrap` dùng `ADMIN_BOOTSTRAP_TOKEN`, chỉ chạy một lần | `account_initialization` |
| Khôi phục Admin | Khóa máy chủ `ADMIN_RECOVERY_KEY` hoặc mã email một lần, giới hạn lần sai; lệnh CLI cần quyền DB | `api/admin_recovery.py`, `scripts/reset_admin_password.py` |
| Ứng viên | Đăng nhập Google, phiên riêng lưu băm, cookie; tách khỏi tài khoản nội bộ | `api/candidate_accounts.py` |
| Website đối tác | Khóa `X-Intake-Key` lưu băm + tiền tố, thu hồi được | `intake_clients` |

## 2. Phân quyền

Ba lớp:

1. **Vai trò hệ thống**: `ADMIN`, `HR_LEAD`, `HR_RECRUITER`, `HIRING_MANAGER` (một người có thể nhiều vai trò). `ADMIN` và `HR_LEAD` là **toàn cục** (thấy mọi vị trí).
2. **Vai trò trên vị trí**: người không toàn cục chỉ thấy vị trí mình được gán.
3. **Quyền riêng lẻ và chia sẻ**: grant trên vị trí (ví dụ xác nhận xóa) và shortlist chia sẻ cho HM từng hồ sơ.

Tóm tắt:

| Hành động | ADMIN | HR_LEAD | HR_RECRUITER | HIRING_MANAGER |
|---|---|---|---|---|
| Tài khoản, cấu hình AI, Gmail, audit, phòng ban | ✓ | — | — | — |
| Tạo vị trí | ✓ | ✓ | ✓ (tự phụ trách) | — |
| Sửa vị trí, JD, tiêu chí; tải CV; đánh giá; đổi trạng thái hồ sơ | ✓ | ✓ | vị trí được gán | — |
| Duyệt tiêu chí bước HR / duyệt thẳng | ✓ | ✓ | được gán (duyệt thẳng phải tự chịu trách nhiệm) | — |
| Duyệt chuyên môn tiêu chí | — | — | — | được gán |
| Xem hồ sơ | ✓ | ✓ | được gán | chỉ hồ sơ được chia sẻ |
| Xem CV gốc, bằng chứng | ✓ | ✓ | được gán | khi share cho phép xem CV |
| Shortlist: chia sẻ / phản hồi | ✓ / — | ✓ / — | được gán / — | — / người nhận |
| Scorecard phỏng vấn | — | — | — | được gán |
| Xuất bản template rubric, kiểm định chất lượng | — | ✓ | — | — |
| Xác nhận xóa dữ liệu (retention) | ✓ | ✓ | chỉ khi có grant | — |

Quy tắc đặc biệt:

- Hai bước duyệt tiêu chí phải do **hai tài khoản khác nhau**. Người tạo, người phụ trách và HM của vị trí là các tài khoản khác nhau.
- Chế độ chia sẻ "chỉ tóm tắt" không lộ email, điện thoại, CV, bằng chứng chi tiết. Link CV đã ký còn dùng được khoảng 10 phút sau khi thu hồi.
- Thu hồi vai trò HR/HM thu hồi luôn các gán vị trí tương ứng.
- Quyền luôn kiểm tra ở **backend**; frontend chỉ ẩn/hiện nút theo cờ trả về.

Bảng đầy đủ kèm hàm kiểm tra trong mã: `docs/PERMISSIONS.md`.

## 3. Dữ liệu cá nhân của ứng viên

### 3.1 Tối thiểu hóa trước khi gửi AI

- Danh tính (tên, email, điện thoại) trích **cục bộ** bằng rule, lưu riêng ở `application_identities`, không gửi model.
- Text CV được **che PII** trước khi lưu và trước mọi lần gọi model: xóa nguyên dòng có nhãn nhạy cảm (họ tên, liên hệ, ngày sinh, tuổi,
  giới tính, hôn nhân, quốc tịch, tôn giáo, sức khỏe, địa chỉ, lương, giấy tờ tùy thân), che email/điện thoại/tên trong text tự do.
- **Giới hạn**: che PII là best effort. Text tự do vẫn có thể chứa thông tin nhận diện. Vì vậy cần model chạy trong mạng được kiểm soát và chặn egress.

### 3.2 Kiểm soát nơi dữ liệu được gửi

| Biện pháp | Chi tiết |
|---|---|
| Endpoint AI nội bộ | `ALLOW_EXTERNAL_API=false` (mặc định): chỉ địa chỉ private/loopback; bật thì bắt buộc HTTPS |
| Danh sách cho phép | Endpoint và model Admin chọn phải nằm trong `LLM_ALLOWED_API_BASES` / `LLM_ALLOWED_MODELS` do người vận hành đặt |
| AI giả lập | `LLM_PROVIDER=mock` bị chặn ngoài development/testing |
| Langfuse | Tắt mặc định; chỉ metadata; gửi nội dung prompt bị chặn khi `APP_ENV=production` |
| Tiêu chí công bằng | Từ chối tiêu chí dựa trên tuổi, giới tính, ngoại hình… |

### 3.3 Đồng ý và quyền của ứng viên

- Đồng ý thu **lúc nộp hồ sơ** (một ô bắt buộc, mặc định không chọn) cho hai mục đích: xử lý cho vị trí này và dùng lại trong Talent Pool.
  Lưu kèm phiên bản thông báo, kênh, thời điểm. **Không gửi email xin đồng ý.**
- Mã rút đồng ý 64 ký tự hiển thị một lần; DB chỉ lưu SHA-256. Rút đồng ý chặn dùng lại trong Talent Pool.
- Ứng viên có tài khoản Google xem được hồ sơ đã nộp và xóa tài khoản của mình.
- Hồ sơ không có đồng ý Talent Pool (HR tải lên, email) không được dùng cho vị trí khác.

### 3.4 Lưu trữ và xóa

- Thời hạn theo chính sách đã duyệt trong DB (hiện: 12 tháng sau khi đóng vị trí; tới 5 năm nếu có đồng ý Talent Pool còn hiệu lực).
- Xóa **thủ công từng hồ sơ**: tạo case → người có quyền xác nhận → OTP → xóa file storage rồi dữ liệu DB trong một transaction.
  Không có job tự xóa hàng loạt. Có thể giữ case khi có yêu cầu pháp lý.
- Sau khi xóa chỉ còn bản ghi với mã ẩn danh để chứng minh đã xóa.

## 4. Bảo vệ đầu vào

| Rủi ro | Biện pháp |
|---|---|
| File độc hại | ClamAV bắt buộc cho kênh công khai, API ngoài và Gmail ngoài development/testing; thiếu cấu hình thì từ chối (fail-closed), backend không khởi động |
| File giả định dạng | Kiểm tra MIME thật, không tin phần mở rộng |
| Bom giải nén / file quá lớn | Giới hạn 10 MB/file, 50 file và 250 MB/lô; giới hạn số trang (20) và số điểm ảnh; body `/v1/public/*` bị chặn trước khi đọc |
| Spam cổng công khai | Rate limit theo IP (băm có muối), khóa advisory theo IP để chặn gửi song song, honeypot. **Chưa có CAPTCHA** |
| Giả mạo IP | `PUBLIC_INTAKE_TRUSTED_PROXY_HOPS` phải bằng đúng số proxy tin cậy; nginx phải nối `X-Forwarded-For` |
| SQL injection | Mọi truy vấn là SQL có tham số (`text()` + `:ten`), không ghép chuỗi |
| Lộ dữ liệu qua lỗi | Lỗi validate (422) chỉ trả câu chung, không lặp lại body (tránh lộ mật khẩu/token) |
| SSRF khi nhập JD từ link | Luôn từ chối địa chỉ private/loopback/link-local/metadata, kiểm tra cả sau mỗi redirect; allowlist host tùy chọn, giới hạn thời gian và kích thước (`JD_IMPORT_*`); chỉ tạo bản nháp |

## 5. Bí mật

| Bí mật | Cách lưu |
|---|---|
| Biến môi trường (`DATABASE_URL`, `SUPABASE_JWT_SECRET`, khóa…) | `backend/.env` trên máy chủ, **không commit** |
| API key AI nhập từ giao diện | Mã hóa Fernet bằng `AI_CONFIG_ENCRYPTION_KEY`, chỉ hiện `••••` + 4 ký tự cuối |
| Refresh token Gmail | Mã hóa bằng `MAILBOX_ENCRYPTION_KEY` (hoặc khóa AI) |
| Mật khẩu, token đặt lại, OTP, mã khôi phục, mã rút đồng ý, khóa đối tác, phiên ứng viên | Chỉ lưu băm |
| IP người nộp | Chỉ lưu băm có muối (`PUBLIC_INTAKE_IP_SALT`) |

## 6. Toàn vẹn và truy vết

- Audit cho mọi thao tác quan trọng, **chỉ thêm** (trigger chặn sửa/xóa), có **chuỗi băm**; `GET /v1/admin/audit/verify` phát hiện sửa đổi.
- Metadata audit không chứa tên, email, nội dung CV.
- Mọi quyết định ngược với gợi ý AI được ghi là override kèm lý do.
- Giới hạn: không chống được người có quyền superuser DB (có thể tắt trigger, khôi phục bản sao cũ). Bù bằng phân quyền DBA tối thiểu và sao lưu ngoài hệ thống.

## 7. Khoảng trống đã biết

| Vấn đề | Mức | Hướng xử lý |
|---|---|---|
| Service-role key Supabase từng nằm trong lịch sử Git | Cao | **Thu hồi / đổi khóa** trước khi dùng project đó cho dữ liệu thật |
| Access token lưu trong `localStorage` | Trung bình | Lộ nếu có XSS; cân nhắc cookie `HttpOnly` + CSRF |
| Che PII chỉ là best effort | Trung bình | Model nội bộ, chặn egress, DLP |
| Chưa có CAPTCHA ở `/apply` | Trung bình | Thêm khi mở công khai rộng |
| Python dependencies chưa khóa phiên bản | Trung bình | Lock file, quét image định kỳ |
| Chưa có giám sát ngoài process cho worker | Trung bình | Giám sát process, log, cảnh báo |
| Chưa đánh giá thiên lệch trên dữ liệu pilot | Trung bình | Đánh giá trên tập được phép trước khi dùng thật |
| Chưa có SSO | Thấp | Kế hoạch sau |
