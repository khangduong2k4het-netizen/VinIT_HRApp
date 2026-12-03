# 0004. AI chỉ gợi ý, con người quyết định

- Trạng thái: Đang áp dụng

## Bối cảnh

Quyết định tuyển dụng ảnh hưởng trực tiếp tới ứng viên và có trách nhiệm pháp lý. Điểm do hệ thống tính có thể sai, nhất là khi
độ phủ bằng chứng thấp hoặc rule chưa hoàn thiện.

## Quyết định

1. **AI không tự shortlist, loại hay đổi trạng thái hồ sơ.** Không có đường code nào để worker hoặc model đổi `application_status`.
2. Mọi thay đổi trạng thái do người có quyền thực hiện, theo ma trận chuyển trạng thái cố định (`api/applications.py` `VALID_TRANSITIONS`),
   có lý do khi loại, và ghi lịch sử + audit.
3. Quyết định ngược với kết luận của hệ thống được ghi nhận là **override** kèm lý do (`services/matching/override_rules.py`), để đo chất lượng AI.
4. Tiêu chí do AI đề xuất chỉ là **bản nháp**; phải được HR và Hiring Manager (hai tài khoản khác nhau) duyệt, hoặc người có thẩm quyền duyệt thẳng
   và nhận trách nhiệm.
5. Thư gửi ứng viên do HR xem lại trước khi gửi; mặc định chỉ lưu lịch sử, không gửi (`CANDIDATE_EMAIL_SEND_MODE=record`).
6. Giao diện ghi rõ điểm chỉ mang tính tham khảo và cảnh báo khi độ phủ thấp.

## Hệ quả

- Mọi tính năng mới dùng AI phải giữ nguyên tắc này: AI tạo gợi ý hoặc bản nháp, người dùng xác nhận.
- Có dữ liệu override để đánh giá và hiệu chỉnh AI (trang Chất lượng AI).

## Tham khảo

- `README.md`, `doc/HRA_PRD.md`
- Mã: `api/applications.py`, `api/criteria.py`, `services/criteria/rules.py`, `services/matching/override_rules.py`
