-- Hết quota: hoãn và tự chấm lại, KHÔNG chấm bằng model khác.
--
-- VẤN ĐỀ
-- ------
-- Đo trên production 2026-12-01: route chính `Top-Tools-Ai-Pro` trả HTTP 402
-- chín lần, hệ thống lặng lẽ chuyển sang `deepseek-v4.1-flash:free`, và **cùng
-- một CV** ra độ phủ 0.89 ở model chính so với 0.30 ở model dự phòng. Hồ sơ bị
-- chấm bởi một model khác hẳn mà không ai được báo.
--
-- Lần sửa trước đã làm cho việc chuyển model *nhìn thấy được* (mã lỗi riêng,
-- cờ `fallback_used`, cảnh báo trên giao diện). Nhưng nhìn thấy một kết quả sai
-- vẫn là có một kết quả sai: HR phải đọc cảnh báo, hiểu nó, và nhớ đừng dùng
-- con số bên cạnh. Với mục tiêu "xếp hạng tự động gần như tuyệt đối", cách duy
-- nhất là **không sinh ra kết quả sai**.
--
-- VẤN ĐỀ THỨ HAI, NẶNG HƠN
-- ------------------------
-- `assessment_runs.status` bị ghi đè bởi lần chấm sau. Khi cấu hình AI đổi
-- (hoặc quota về), việc chấm lại tạo ra **assessment_id mới**, và hồ sơ cũ —
-- thứ đã sinh ra bảng xếp hạng HR đang nhìn — bị đẩy khỏi "bản mới nhất".
-- Nghĩa là không có chỗ nào lưu "hồ sơ này đang chờ vì hết quota": trạng thái
-- đó chỉ tồn tại ở tầng operation, và operation thì không nói được hồ sơ NÀO.
--
-- VÌ SAO KHÔNG DÙNG LẠI 'FAILED'
-- -----------------------------
-- `FAILED` nghĩa là "đã thử và hỏng, cần người xem". Hết quota là "chưa thử
-- được, sẽ tự thử lại". Gộp hai thứ này làm hỏng đúng chỉ số mà HR cần: tỉ lệ
-- hồ sơ cần người can thiệp. Nếu mọi lần hết quota đều thành FAILED thì không
-- phân biệt được "hệ thống đang hỏng" với "hệ thống đang chờ tiền".

-- 1. Cho phép trạng thái mới trên operations -------------------------------
ALTER TABLE app_private.operations
    DROP CONSTRAINT IF EXISTS operations_status_check;

ALTER TABLE app_private.operations
    ADD CONSTRAINT operations_status_check
    CHECK (status IN ('PENDING', 'PROCESSING', 'COMPLETED', 'FAILED', 'DEFERRED'));

COMMENT ON COLUMN app_private.operations.status IS
    'DEFERRED: chưa xử lý được vì lý do tạm thời (hết quota nhà cung cấp), sẽ tự chạy lại. Khác FAILED (đã thử và hỏng, cần người xem).';

-- 2. Cho phép trạng thái mới trên assessment_runs --------------------------
ALTER TABLE app_private.assessment_runs
    DROP CONSTRAINT IF EXISTS assessment_runs_status_check;

ALTER TABLE app_private.assessment_runs
    ADD CONSTRAINT assessment_runs_status_check
    CHECK (status IN ('PENDING', 'PROCESSING', 'COMPLETED', 'FAILED', 'DEFERRED', 'SUPERSEDED'));

COMMENT ON COLUMN app_private.assessment_runs.status IS
    'DEFERRED: hồ sơ chưa được chấm vì hết quota; sẽ tự chấm lại. SUPERSEDED: lần chờ đã được thay bằng lần chấm mới (dấu vết, không phải kết quả). Không có điểm, không có hạng — và đó là điều đúng: một con số sai tệ hơn một ô trống.';

-- 3. Lịch chạy lại ---------------------------------------------------------
-- Không dùng cột riêng: `operations` đã có `created_at`, và hàng đợi vốn quét
-- theo `created_at`. Một cột `deferred_until` sẽ phải giữ đồng bộ với nó ở ba
-- nơi (đặt lịch, quét, huỷ) mà không thêm khả năng gì. Thay vào đó, lần chạy
-- lại được đánh dấu bằng `error_code` cùng một bộ đếm đã có sẵn.
ALTER TABLE app_private.operations
    ADD COLUMN IF NOT EXISTS deferred_until TIMESTAMPTZ;

COMMENT ON COLUMN app_private.operations.deferred_until IS
    'Mốc sớm nhất được thử lại. NULL với mọi trạng thái khác DEFERRED. Hàng đợi bỏ qua DEFERRED cho tới mốc này, nên hết quota không tạo vòng lặp nóng.';

-- Truy vấn hàng đợi lọc `status IN ('PENDING','PROCESSING')` rồi mới xét
-- `deferred_until`; chỉ mục này giữ chi phí của bước lọc thêm ở mức không đáng kể.
CREATE INDEX IF NOT EXISTS idx_operations_deferred
    ON app_private.operations (deferred_until)
    WHERE status = 'DEFERRED';
