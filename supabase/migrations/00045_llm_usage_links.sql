-- Chi phí mỗi lần chấm: gắn bản ghi sử dụng LLM với assessment sinh ra nó.
--
-- VẤN ĐỀ
-- ------
-- `llm_usage_attempts` ghi lại từng lần gọi nhà cung cấp (token, giá, chi phí ước
-- tính) nhưng **không có cột nào** nối nó với việc nghiệp vụ đã sinh ra lần gọi
-- đó. Kết quả: trả lời được "tháng này tốn bao nhiêu" và "model nào tốn nhất",
-- nhưng không trả lời được "một lần chấm tốn bao nhiêu" hay "model B có rẻ hơn
-- model A cho cùng một hồ sơ không" — những câu hỏi duy nhất khiến người ta đổi
-- cấu hình AI. Đó là lý do cột này tồn tại.
--
-- VÌ SAO KHÔNG CÓ KHOÁ NGOẠI
-- -------------------------
-- Đây là quyết định có chủ ý, không phải thiếu sót.
--
-- `llm_usage_attempts` **không bao giờ bị purge hay retention xoá**: không có
-- câu lệnh nào trong `test_data_purge.py` hay `retention.py` nhắc tới bảng này
-- (đã kiểm). Nghĩa là mọi giá trị đặt vào đây sẽ sống lâu hơn thứ nó trỏ tới.
--
--   * `ON DELETE CASCADE` sẽ xoá bản ghi chi phí khi assessment bị xoá — tức là
--     xoá số liệu về tiền đã tiêu thật. Báo cáo chi phí theo thời gian sẽ hụt
--     đúng những tháng có nhiều yêu cầu xoá dữ liệu, và không ai biết là đã hụt.
--   * `ON DELETE SET NULL` cần quyền UPDATE trên bảng, và biến "đã xoá" thành
--     "chưa từng có" — không phân biệt được với lần chấm trước khi có cột này.
--   * Khoá ngoại thường còn chặn xoá khi có dòng tham chiếu, làm hỏng chính
--     luồng purge mà cột này không được phép cản.
--
-- Vì vậy: cột UUID thường, **không** ràng buộc. Sau khi assessment bị xoá, giá
-- trị còn lại là một id mồ côi — và đó là hành vi mong muốn: bản ghi chi phí vẫn
-- đúng về số tiền, chỉ không còn trỏ tới hồ sơ nào.
--
-- VỀ QUYỀN RIÊNG TƯ
-- -----------------
-- Một UUID không phải nội dung CV, không phải tên ứng viên, không phải ghi chú
-- HR. Nhưng nó **là** một định danh: nếu ai đó có cả bảng `assessment_runs` và
-- bảng này, họ nối được chi phí với hồ sơ. Sau khi purge, `assessment_runs`
-- không còn dòng nào mang id đó, nên phép nối không còn thực hiện được. Đó là
-- mức bảo vệ mà bảng telemetry vốn được hưởng; không thêm gì và không bớt gì.
--
-- VÌ SAO CẢ operation_id
-- ----------------------
-- `assessment_id` chỉ tồn tại với capability ASSESSMENT. `CV_PROCESSING` (đọc và
-- trích xuất CV) và `CRITERIA_GENERATION` cũng gọi LLM và cũng tốn tiền, nhưng
-- không có assessment nào để bám vào. `operation_id` có mặt cho **mọi**
-- capability và đã nằm sẵn trên `assessment_runs`, nên nó là mốc chung: chi phí
-- của một lượt xử lý = mọi attempt có cùng `operation_id`; chi phí của một lần
-- chấm = mọi attempt có cùng `assessment_id`.
--
-- Dòng cũ: NULL cho cả hai. "Không rõ" — không phải 0 đồng, và không phải suy
-- đoán bằng cách ghép theo thời gian (ghép như vậy sẽ gán chi phí của lượt xử lý
-- này cho hồ sơ khác đang chạy song song).

ALTER TABLE app_private.llm_usage_attempts
    ADD COLUMN assessment_id UUID,
    ADD COLUMN operation_id UUID;

COMMENT ON COLUMN app_private.llm_usage_attempts.assessment_id IS
    'Assessment đã sinh ra lần gọi này. CỐ Ý không có khoá ngoại: bảng usage không bị purge, nên ràng buộc sẽ hoặc chặn purge hoặc xoá mất số liệu chi phí. NULL = dòng cũ hoặc capability không tạo assessment.';
COMMENT ON COLUMN app_private.llm_usage_attempts.operation_id IS
    'Operation bao lần gọi này (có cho mọi capability). Cùng lý do không có khoá ngoại. NULL = dòng cũ.';

-- Truy vấn chính là "chi phí của assessment này" và "chi phí theo assessment
-- trong N ngày". Partial index để không đánh index cho hàng trăm nghìn dòng cũ
-- sẽ luôn NULL ở hai cột này.
CREATE INDEX llm_usage_attempts_assessment_idx
    ON app_private.llm_usage_attempts (assessment_id, created_at DESC)
    WHERE assessment_id IS NOT NULL;

CREATE INDEX llm_usage_attempts_operation_idx
    ON app_private.llm_usage_attempts (operation_id)
    WHERE operation_id IS NOT NULL;
