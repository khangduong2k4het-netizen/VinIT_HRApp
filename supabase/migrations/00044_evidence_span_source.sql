-- Trích dẫn "máy tìm thấy" có nhiều mức chắc chắn, và giao diện đang gộp hết.
--
-- VẤN ĐỀ
-- ------
-- `processor.py` đã phân biệt hai cách tìm trích dẫn trong CV:
--
--   * `EXACT`    — chuỗi khớp nguyên văn sau khi chuẩn hoá khoảng trắng;
--   * `TOLERANT` — khớp sau khi bỏ dấu câu/gạch nối, hoặc nối các mảnh rời.
--
-- Nhưng giá trị đó chỉ được gán vào một dict trong bộ nhớ rồi **biến mất**:
-- không có cột nào nhận, không có API nào trả, giao diện không hiển thị. Nghĩa
-- là HR đọc một trích dẫn có thể lệch vài chữ so với CV mà không có cách nào
-- biết, dù hệ thống đã biết. Trong một sản phẩm mà mọi kết luận phải truy được
-- về câu trong CV, đó là thông tin sống còn bị bỏ đi ở bước cuối.
--
-- VÌ SAO LÀ CỘT RIÊNG, KHÔNG DÙNG `verification_status`
-- ----------------------------------------------------
-- `verification_status` trả lời "bằng chứng này có dùng được không"
-- (VERIFIED / FAILED / MANUAL_FIX). Còn `span_source` trả lời "nó khớp chặt
-- tới mức nào". Hai câu hỏi độc lập: một trích dẫn TOLERANT vẫn là VERIFIED
-- (máy đã đối chiếu và thấy khớp), chỉ là khớp lỏng hơn. Gộp vào một cột thì
-- phải thêm giá trị vào CHECK constraint của cột đang có dữ liệu production, và
-- mỗi lần đọc phải đoán xem giá trị đó nói về việc gì.
--
-- GIÁ TRỊ
-- -------
-- NULL cho mọi dòng cũ và cho mọi trích dẫn không do máy tìm (HR dán vào):
-- "không rõ / không áp dụng" — không phải EXACT. Ghi EXACT cho dữ liệu cũ là
-- khẳng định một điều chưa từng được kiểm.

ALTER TABLE app_private.evidence_items
    ADD COLUMN span_source TEXT
    CHECK (span_source IN ('EXACT', 'TOLERANT'));

COMMENT ON COLUMN app_private.evidence_items.span_source IS
    'Mức khớp của trích dẫn với văn bản CV: EXACT (nguyên văn) hoặc TOLERANT (bỏ dấu câu / nối mảnh). NULL = không do máy tìm hoặc dòng cũ.';
