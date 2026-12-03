-- Nhận CV thật từ hộp thư tuyển dụng (IMAP).
--
-- Ba thay đổi, mỗi cái vì một ràng buộc có thật trong schema hiện tại:
--
-- 1. `applications.source_code` và `cv_batches.intake_source` chỉ chấp nhận
--    CAREERS / EMAIL_TEST / *_DEMO. Thêm 'EMAIL'.
--
--    Vì sao KHÔNG dùng lại 'EMAIL_TEST': nó là nguồn của luồng dữ liệu TỔNG
--    HỢP. Hồ sơ EMAIL_TEST có tên/email bị ghi đè bằng hằng số và **không có**
--    bằng chứng consent (xem `careers_intake._commit_intake`). Trộn hồ sơ thật
--    vào cùng một mã nguồn là cách để sau này không phân biệt được cái nào là
--    dữ liệu thử — và để một script dọn dữ liệu test xoá nhầm CV thật.
--
-- 2. Bảng theo dõi thư riêng. Không dùng `gmail_test_messages`: bảng đó khoá
--    theo `(mailbox_hash, message_id)` của Gmail API, còn ở đây khoá là
--    `(mailbox_hash, uid_validity, uid)` của IMAP — cùng một lá thư có UID
--    khác nhau trên hai máy chủ. Dùng chung bảng sẽ phải nới CHECK của cột
--    `status` và trộn hai cách định danh khác nhau vào một khoá duy nhất.
--
-- 3. Không có bí mật nào ở đây: App Password nằm trong biến môi trường, không
--    bao giờ vào DB. Nội dung thư cũng không lưu: chỉ trạng thái và lý do.

ALTER TABLE app_private.applications
    DROP CONSTRAINT IF EXISTS application_actor_source_check;
ALTER TABLE app_private.applications
    ADD CONSTRAINT application_actor_source_check CHECK (
        created_by IS NOT NULL
        OR source_code = ANY (ARRAY['CAREERS', 'EMAIL', 'EMAIL_TEST', 'CAREERS_DEMO', 'EMAIL_DEMO'])
    );

ALTER TABLE app_private.cv_batches
    DROP CONSTRAINT IF EXISTS batch_actor_source_check;
ALTER TABLE app_private.cv_batches
    ADD CONSTRAINT batch_actor_source_check CHECK (
        uploaded_by IS NOT NULL
        OR intake_source = ANY (ARRAY['CAREERS', 'EMAIL', 'EMAIL_TEST', 'CAREERS_DEMO', 'EMAIL_DEMO'])
    );

CREATE TABLE IF NOT EXISTS app_private.mail_intake_messages (
    receipt_id uuid PRIMARY KEY DEFAULT uuid_generate_v4(),
    -- Băm chứ không lưu địa chỉ: bảng này không cần biết hộp thư nào, và một
    -- bản ghi bị lộ sẽ không tiết lộ địa chỉ nhận CV.
    mailbox_hash text NOT NULL CHECK (mailbox_hash ~ '^[0-9a-f]{64}$'),
    -- UIDVALIDITY nằm trong khoá: máy chủ IMAP đánh lại số thứ tự khi di trú hộp
    -- thư, và UID 12 hôm qua / UID 12 hôm nay là hai lá thư khác nhau.
    uid_validity bigint NOT NULL CHECK (uid_validity >= 0),
    uid bigint NOT NULL CHECK (uid >= 0),
    message_id text NOT NULL CHECK (length(message_id) BETWEEN 1 AND 200),
    -- ACCEPTED: đã tạo hồ sơ và đã xếp lịch chấm điểm.
    -- REVIEW:   cần người xem (không rõ mã vị trí, thiếu tệp, chưa quét được...).
    -- DUPLICATE: cùng ứng viên nộp lại cho cùng vị trí — KHÔNG tạo hồ sơ thứ hai.
    -- FAILED:  lỗi tạm thời (Storage/DB); lần chạy sau thử lại.
    status text NOT NULL CHECK (status IN ('PENDING', 'ACCEPTED', 'REVIEW', 'DUPLICATE', 'FAILED')),
    reason text CHECK (reason IS NULL OR length(reason) <= 120),
    position_code text CHECK (position_code IS NULL OR length(position_code) <= 40),
    application_id uuid REFERENCES app_private.applications(application_id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (mailbox_hash, uid_validity, uid)
);

-- Truy vấn nóng của màn theo dõi: "còn gì cần người xem".
CREATE INDEX IF NOT EXISTS mail_intake_review_idx
    ON app_private.mail_intake_messages (updated_at DESC)
    WHERE status IN ('REVIEW', 'FAILED');

ALTER TABLE app_private.mail_intake_messages ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON app_private.mail_intake_messages FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT, UPDATE, DELETE ON app_private.mail_intake_messages TO service_role;

COMMENT ON TABLE app_private.mail_intake_messages IS
    'Theo dõi thư ứng tuyển đọc qua IMAP. Không lưu nội dung thư hay địa chỉ hộp thư.';
