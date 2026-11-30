-- Hai câu hỏi khác nhau đang dùng chung một cờ, và một luật cứng không đo được.
--
-- VẤN ĐỀ 1 — hai loại rủi ro, một cờ
-- ----------------------------------
-- `matching_status = 'NEEDS_HR_VERIFICATION'` hiện gộp hai chuyện rất khác nhau:
--
--   a) bằng chứng nói chung còn mỏng (evidence_coverage < ngưỡng);
--   b) có một tiêu chí MUST_HAVE còn chưa rõ, dù 3/4 tiêu chí bắt buộc khác đã rõ.
--
-- Hai chuyện này cần hai hành động khác nhau của HR. (a) là "đọc thêm CV"; (b)
-- là "trả lời đúng một câu hỏi". Gộp làm một thì hàng đợi chỉ nói được "cần xác
-- minh", HR phải mở hồ sơ mới biết là loại nào, và thống kê trên dashboard
-- không tách được hai nguyên nhân.
--
-- VẤN ĐỀ 2 — luật cứng thay cho phép đo
-- ------------------------------------
-- Luật cũ: còn **bất kỳ** tiêu chí MUST_HAVE nào UNCLEAR ⇒ cả hồ sơ cần xác
-- minh. Trên dữ liệu thật của một vị trí (4 must-have, trọng số 30/30/25/15),
-- một hồ sơ có 3/4 must-have đã rõ, coverage must-have = 0.75, coverage toàn bộ
-- = 0.82, nhưng vẫn không có số thứ hạng vì một tiêu chí nặng 25% chưa rõ.
-- Trong khi đó hồ sơ khác coverage 0.64 lại được xử lý như nhau.
--
-- Luật mới: hồ sơ cần HR khi **phần MUST_HAVE** chưa đủ rõ, và "đủ rõ" là một
-- số đo được (`settings.MIN_MANDATORY_COVERAGE`), không phải một luật đếm.
-- Đổi ngưỡng từ 0.7 xuống chỉ có tác dụng khi phần must-have thật sự thấp —
-- đó chính là hành vi mong muốn.
--
-- VÌ SAO PHẢI LƯU CẢ HAI CỘT
-- -------------------------
-- Không suy ra được từ dữ liệu cũ:
--
--   * `evidence_coverage` là coverage **toàn bộ** rubric, trộn cả nice-to-have,
--     nên nó không nói được phần must-have đủ rõ hay chưa.
--   * Không đếm lại được từ `criterion_assessment_results` một cách trung thực:
--     `weight_in_group` là **số hiện tại** của rubric, còn điểm đã lưu được tính
--     bằng trọng số lúc chấm. Sửa trọng số sau đó là bình thường, và khi đó phép
--     tính lại sẽ nói về một lần chấm chưa từng xảy ra.
--
-- Nên mỗi lần chấm ghi lại đúng con số nó đã dùng, cùng lúc với điểm.
--
-- GIÁ TRỊ CŨ
-- ----------
-- NULL, không phải 0. Một dòng cũ chưa từng đo phần must-have; ghi 0 là nói
-- "phần must-have không có bằng chứng nào", một khẳng định sai và sẽ khiến mọi
-- hồ sơ cũ hiện là tệ nhất. Người đọc phải phân biệt "chưa đo" với "đo được 0".

ALTER TABLE app_private.assessment_runs
    ADD COLUMN mandatory_coverage NUMERIC(3, 2),
    --: Cờ riêng cho "còn câu hỏi must-have chưa trả lời", tách khỏi
    --: `matching_status`. Đặt tên theo *hành động* chứ không theo trạng thái:
    --: người đọc hàng đợi cần biết phải làm gì.
    ADD COLUMN needs_mandatory_review BOOLEAN NOT NULL DEFAULT FALSE;

COMMENT ON COLUMN app_private.assessment_runs.mandatory_coverage IS
    'Độ phủ của riêng nhóm MUST_HAVE tại lần chấm này (0..1). NULL = lần chấm cũ chưa đo.';
COMMENT ON COLUMN app_private.assessment_runs.needs_mandatory_review IS
    'Còn tiêu chí MUST_HAVE chưa đủ rõ; tách khỏi matching_status để hàng đợi nói được "còn câu hỏi bắt buộc" thay vì "cần xác minh" chung.';

-- Truy vấn của hàng đợi lọc theo cờ này trong phạm vi một vị trí và lần chấm
-- mới nhất, nên index phải bắt đầu bằng position_id.
CREATE INDEX idx_assessment_runs_mandatory_review
    ON app_private.assessment_runs (position_id, needs_mandatory_review)
    WHERE needs_mandatory_review;
