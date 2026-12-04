# 0003. Thu đồng ý khi nộp hồ sơ, không gửi email xin đồng ý

- Trạng thái: Đang áp dụng
- Ngày: 2026-11-18 (thông báo đồng ý `v4`: 2026-11-19)

## Bối cảnh

Dùng lại CV cho vị trí khác (Talent Pool) và xử lý hồ sơ bằng AI cần sự đồng ý của ứng viên.
Từng có phương án HRA gửi email xin đồng ý hoặc link cập nhật CV cho ứng viên. Phương án này cần kênh email ổn định, theo dõi phản hồi,
và tạo thêm luồng liên lạc với ứng viên mà chủ dự án không muốn.

## Quyết định

1. **Không gửi email xin đồng ý.** Đồng ý được thu **ngay lúc nộp hồ sơ**.
2. Cổng `/apply` có **một ô đồng ý bắt buộc**, mặc định không chọn, gộp hai mục đích: xử lý hồ sơ cho vị trí này và dùng lại trong Talent Pool.
   Nộp kèm phiên bản thông báo (`PUBLIC_INTAKE_NOTICE_VERSION`, hiện `v4`); sai phiên bản thì API từ chối (409).
3. Sau này một **website ứng viên riêng** thu CV cùng ô đồng ý và đẩy vào HRA qua API server-to-server (`/v1/intake`, header `X-Intake-Key`),
   gửi kèm phiên bản thông báo và thời điểm đồng ý. `/apply` hiện là bản thay thế tạm cho luồng đó.
4. Ứng viên nhận **mã rút đồng ý** hiển thị một lần; DB chỉ lưu băm. Rút đồng ý chặn dùng lại trong Talent Pool, không tự xóa hồ sơ gốc.
5. Quyền dùng lại có hạn 60 tháng (`TALENT_POOL_RETENTION_MONTHS`). Đồng ý đã ghi theo phiên bản cũ giữ nguyên, không tự cập nhật;
   CV HR tự tải lên không được tự ghi đồng ý.

## Hệ quả

- Không có luồng email nào xin đồng ý trong mã; đừng thêm lại nếu chưa có quyết định mới.
- Đổi câu chữ thông báo phải tăng phiên bản ở cả frontend (`CONSENT_NOTICE_VERSION` trong `frontend/src/lib/publicApply.ts`) và backend
  (`PUBLIC_INTAKE_NOTICE_VERSION`), triển khai đồng thời.
- Hồ sơ đến từ kênh không thu đồng ý (HR tải lên, email) không tự vào Talent Pool.

## Tham khảo

- `doc/phase3/P3-3_PUBLIC_INTAKE.md`, `doc/phase3/P3-1_TALENT_POOL_SPEC.md`
- Mã: `api/public_intake.py`, `api/partner_intake.py`, `services/intake/submission.py`, `api/talent_pool.py`
