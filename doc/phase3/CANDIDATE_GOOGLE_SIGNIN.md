# Tài khoản ứng viên: đăng nhập bằng Google

Trang `/apply/account` cho ứng viên đăng nhập bằng Google. Google xác nhận email nên HRApp **không gửi email xác minh** và **không lưu mật khẩu**. Sau lần đăng nhập đầu, ứng viên nhập số điện thoại và đồng ý một lần. Tài khoản là tùy chọn: nộp hồ sơ ẩn danh vẫn hoạt động.

## Bật trên máy thử
1. Google Cloud Console > APIs & Services > Credentials > Create credentials > OAuth client ID > **Web application**. Dùng dự án riêng để thử, khác với client Gmail dùng để đọc hộp thư CV.
2. Authorised redirect URI: `http://localhost:3100/v1/public/candidate/google/callback` (bản 3100; bản 3000 thì đổi cổng). Nếu OAuth consent screen đang ở chế độ Testing, thêm Gmail của anh vào Test users.
3. `backend\.env`:
```
CANDIDATE_ACCOUNTS_ENABLED=true
CANDIDATE_GOOGLE_CLIENT_ID=<client id>
CANDIDATE_GOOGLE_CLIENT_SECRET=<client secret>
APP_PUBLIC_URL=http://localhost:3100
```
4. Khởi động lại API, mở `http://localhost:3100/apply`, bấm "Đăng nhập bằng Google". Không commit `.env`, không dán secret vào chat.

## Dữ liệu và quyền riêng tư
- Bảng `candidate_accounts` giữ google_sub, email, họ tên, số điện thoại, thời điểm đồng ý; không có mật khẩu.
- Xóa tài khoản xóa các trường trên; hồ sơ đã nộp vẫn ở HR theo quy tắc lưu trữ, chỉ mất liên kết với tài khoản.
- Phiên là cookie HttpOnly riêng cho `/v1/public`, tách khỏi đăng nhập nhân sự.
- Khi dùng VinUni Outlook về sau, cần thêm đăng nhập Microsoft (chưa làm).
