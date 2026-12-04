# 0002. Che danh tính ứng viên trước khi gửi model

- Trạng thái: Đang áp dụng

## Bối cảnh

CV chứa dữ liệu cá nhân: tên, email, số điện thoại, ngày sinh, địa chỉ, đôi khi giới tính, tình trạng hôn nhân, tôn giáo, sức khỏe, lương.
Đánh giá bằng model không cần những thông tin này. Gửi chúng đi làm tăng rủi ro lộ dữ liệu và rủi ro thiên lệch
(model bị ảnh hưởng bởi tên, giới tính, tuổi).

## Quyết định

1. Ngay sau khi đọc file, worker **che PII** trong text (`services/intake/redaction.py`): xóa nguyên dòng có nhãn nhạy cảm
   ("Họ và tên:", "Email:", "Ngày sinh:", "Địa chỉ:", "Lương:"…), email, URL, số điện thoại, và tên ứng viên ở dòng đầu.
2. **Chỉ lưu bản đã che** làm text trích xuất. Mọi lần gọi model và bộ kiểm tra trích dẫn dùng đúng bản này, kể cả khi đánh giá lại.
3. **Danh tính trích cục bộ**, không gửi model (`services/intake/candidate_name.py`, `identity_matching.py`) và lưu tách riêng để HR xem.
4. Không ghi log giá trị bị che và không giữ bảng đối chiếu để khôi phục.
5. Ghi chú riêng của HR không gửi AI.

## Hệ quả

- Che bằng regex là **best effort**: có thể sót thông tin không có nhãn trong văn bản tự do, hoặc che nhầm.
  Vẫn cần model chạy trong mạng được kiểm soát, chặn egress (`ALLOW_EXTERNAL_API=false` mặc định) và phê duyệt riêng trước khi dùng CV thật.
- Langfuse (nếu bật) mặc định chỉ ghi metadata; ghi nội dung bị chặn ở production.
- Trích dẫn bằng chứng hiển thị cho HR là đoạn đã che.

## Tham khảo

- `archive/BE_handover/03_PII_MASKING.md` (đề xuất API che PII cho AI Core)
- Mã: `workers/processing/extraction.py`, `services/intake/redaction.py`
