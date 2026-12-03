# Nhận CV qua hộp thư tuyển dụng (IMAP)

Trạng thái: **code xong, chưa chạy với hộp thư thật** (chưa có App Password).

## Luồng

```
ứng viên gửi mail  →  hộp thư riêng (INBOX)
                          │
              cron mỗi 2 phút: backend/scripts/mail_intake_pull.py --confirm-live
                          │
        ┌─────────────────┴─────────────────┐
        │  1. IMAP, chỉ đọc (readonly=True)  │
        │  2. SINCE (lookback+1) ngày        │
        │  3. dedupe (mailbox, UIDVALIDITY, UID)
        │  4. tìm mã vị trí: tiêu đề → thân thư
        │     ├─ không có mã        → REVIEW
        │     ├─ 2 mã khác nhau    → REVIEW  (không đoán)
        │     └─ mã không có trong DB → REVIEW
        │  5. vị trí OPEN, còn hạn, rubric APPROVED
        │     └─ không đạt         → REVIEW
        │  6. cùng email + cùng vị trí đã có? → DUPLICATE
        │  7. tệp .pdf/.docx đầu tiên
        │  8. ClamAV; không quét được → REVIEW (fail-closed)
        └─────────────────┬─────────────────┘
                          │
                 _commit_intake(source='EMAIL')
                          │
              INSERT operations('CV_PROCESSING','PENDING')
                          │
        worker poll 5 giây → tự chấm điểm → xếp hạng
```

**Phần "tự động" không phải code mới.** Hạ tầng worker đã chạy sẵn cho form
`/careers`: `_commit_intake` ghi một `operations` PENDING và
`processor._run_loop` nhặt lấy mỗi 5 giây. Nhận mail chỉ cần ghi được hồ sơ vào
đúng chỗ đó.

## Vì sao IMAP chứ không phải Gmail API

| | IMAP + App Password | Gmail API + OAuth |
|---|---|---|
| Cần | App Password | OAuth client JSON, consent screen, token 0600, callback |
| Endpoint công khai | không | không (nếu polling), có (nếu Pub/Sub) |
| Token hết hạn | không | có (chế độ test của Google) |
| Thêm dependency | không (`imaplib` stdlib) | `google-auth-oauthlib` |

`gmail_test.py` (luồng cũ) dùng OAuth vì nó phải chạy trong vòng thử nghiệm có
consent screen. Luồng này không cần, nên chọn cách ít bộ phận chuyển động hơn.

## Cấu hình

```bash
MAIL_INTAKE_ENABLED=true
MAIL_INTAKE_IMAP_USER=tuyendung@congty.vn
MAIL_INTAKE_IMAP_PASSWORD=<app password>      # không đưa vào Git, không log
MAIL_INTAKE_MAILBOX=INBOX
MAIL_INTAKE_LOOKBACK_DAYS=2
MAIL_INTAKE_BATCH_LIMIT=25
CLAMAV_UNIX_SOCKET=/run/clamav/clamd.ctl      # bắt buộc, nếu không thì fail-closed
```

Gmail: bật 2FA → App Password (16 ký tự) → dán vào biến môi trường. Không cần
Google Cloud, không cần consent screen.

Cron:

```cron
*/2 * * * * cd /home/ubuntu/hra && backend/.venv/bin/python \
  backend/scripts/mail_intake_pull.py --confirm-live >> /var/log/hra-mail.log 2>&1
```

Chạy tay để xem trước (không ghi gì): bỏ `--confirm-live`.

## Ứng viên gửi mail thế nào

Tiêu đề hoặc nội thư chứa mã vị trí, ví dụ `IT-0001`. Mã hiển thị trong màn
quản lý vị trí và trên `/careers`.

Không có mã → thư vào hàng đợi REVIEW, **không** đoán vị trí. Hồ sơ nằm sai vị
trí sẽ chen vào bảng xếp hạng của vị trí đó và đẩy một ứng viên thật xuống.

## Những gì cố ý KHÔNG làm

- **Không lưu nội dung thư.** Chỉ trạng thái và lý do. Xem lại thư thì mở Gmail.
- **Không đánh dấu đã đọc, không xoá, không di chuyển thư.** `readonly=True`
  khiến máy chủ từ chối mọi lệnh ghi.
- **Không ghi bằng chứng consent.** Ứng viên gửi mail không thấy form, không
  đồng ý điều gì. Ghi một dòng "đã đồng ý" cho họ là tạo bằng chứng không có
  thật. `_commit_intake` chỉ tạo consent cho `source='CAREERS'`.
- **Không tự nhập khi thiếu antivirus** (trừ khi bật `MAIL_INTAKE_ALLOW_UNSCANNED`,
  mặc định tắt).
- **Không đọc toàn bộ hộp thư cũ** — `SINCE` chỉ lùi `LOOKBACK_DAYS + 1` ngày.

## Còn thiếu (nói thẳng)

1. **Consent / đường rút.** Luồng `/careers` có opt-in và mã rút. Ứng viên gửi
   mail thì không có cách nào rút. Đây là thiếu sót thật của luồng này, không
   phải chi tiết nhỏ — cần làm trước khi dùng với ứng viên thật.
2. **Retention.** Chưa có chính sách xoá theo thời gian cho hồ sơ nguồn `EMAIL`.
3. **Màn hình theo dõi.** Bảng `mail_intake_messages` đã có dữ liệu nhưng chưa
   có giao diện. Hiện xem bằng SQL.
4. **Chưa chạy lần nào với hộp thư thật.** Toàn bộ test dùng MIME dựng tay và
   DB giả. Lần chạy thật đầu tiên là phép đo đầu tiên.

## Truy vấn vận hành

```sql
-- còn gì cần người xem
SELECT status, reason, position_code, count(*)
FROM app_private.mail_intake_messages
WHERE status IN ('REVIEW','FAILED') GROUP BY 1,2,3 ORDER BY 4 DESC;

-- thư nào vừa thành hồ sơ
SELECT m.receipt_id, m.position_code, a.application_id, m.updated_at
FROM app_private.mail_intake_messages m
LEFT JOIN app_private.applications a ON a.application_id = m.application_id
WHERE m.status = 'ACCEPTED' ORDER BY m.updated_at DESC LIMIT 20;
```
