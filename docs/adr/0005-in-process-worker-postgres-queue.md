# 0005. Worker chạy trong process API, hàng đợi là bảng PostgreSQL

- Trạng thái: Đang áp dụng

## Bối cảnh

Xử lý CV (đọc file, OCR, gọi model) mất từ vài giây tới vài phút mỗi hồ sơ, không thể làm trong request HTTP.
Hệ thống chạy cho một trường, lưu lượng nhỏ, đội vận hành nhỏ. Thêm Redis/Celery hay message broker nghĩa là thêm dịch vụ phải triển khai,
giám sát và sao lưu.

## Quyết định

1. Hàng đợi là bảng `app_private.operations` (capability `CV_PROCESSING`, `ASSESSMENT`, `RANKING`, `TALENT_POOL_SCAN`).
2. Worker là **thread trong process API** (`workers/processing/loop.py`), khởi động ở `main.py`; poll bảng hàng đợi.
3. Mỗi lần chạy giữ **advisory lock theo session** của PostgreSQL, ghi `worker_token`, heartbeat; trước khi commit kiểm tra còn là chủ job (fencing).
   Worker khác chỉ nhận lại job khi lock cũ được giải phóng (session chết), không dựa vào heartbeat.
4. Mỗi vị trí chỉ có một tác vụ xử lý chạy cùng lúc.
5. Scheduler retention và listener Gmail cũng là thread trong process API, tắt mặc định.

## Hệ quả

- Triển khai đơn giản: chỉ PostgreSQL + API + frontend.
- Gọi model là **at-least-once**: khi khôi phục sau sự cố, model có thể bị gọi lại; storage có thể còn file thừa của lần chạy trước.
- Khôi phục có thể chậm khi session PostgreSQL cũ chưa bị phát hiện là đã chết. Heartbeat không chứng minh worker còn sống;
  cần giám sát từ bên ngoài ([RUNBOOK.md](../RUNBOOK.md#worker-kẹt-hoặc-hàng-đợi-không-chạy)).
- Chạy nhiều bản API cùng lúc vẫn an toàn nhờ advisory lock, nhưng mỗi bản đều chạy worker. Nếu cần tách worker ra process riêng hoặc
  mở rộng, đây là điểm phải viết ADR mới.

## Tham khảo

- `DEPLOYMENT.md` mục "Phục hồi worker và giám sát"
- Mã: `workers/processing/loop.py`, `workers/processing/common.py`
