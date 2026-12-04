# Luồng nghiệp vụ chính

Từ tạo vị trí đến lưu trữ/xóa dữ liệu. Mỗi bước ghi trạng thái, ai làm (xem [PERMISSIONS.md](PERMISSIONS.md)) và mã chính.
Nguyên tắc xuyên suốt: **AI chỉ đề xuất**; mọi quyết định tuyển dụng do người có quyền thực hiện và được ghi audit
(`services/audit.py`, bảng `app_private.audit_events`).

```mermaid
flowchart LR
  A[Tạo vị trí + JD] --> B[Tiêu chí nháp AI]
  B --> C[HR duyệt] --> D[HM duyệt] --> E[Tiêu chí APPROVED]
  B -. duyệt thẳng .-> E
  E --> F[Nhận CV]
  F --> G[Worker: đọc, che PII, profile]
  G --> H[Đánh giá + xếp hạng]
  H --> I[HR xem xét, đổi trạng thái]
  I --> J[Shortlist chia sẻ HM]
  J --> K[Phỏng vấn, scorecard]
  K --> L[Offer / kết thúc]
  L --> M[Đóng vị trí]
  M --> N[Retention: xác nhận và xóa]
```

## 1. Tạo vị trí

- HR chọn phòng ban; mã vị trí tự sinh theo mẫu của phòng ban (ví dụ `REQ-IT-{SEQ:000}` → `REQ-IT-001`).
- Nhập JD (phiên bản 1), chọn Hiring Manager (khác người tạo và người phụ trách). Có thể nhập JD từ link tin tuyển dụng công khai
  (`POST /positions/jd-import`, chỉ tạo bản nháp để HR xem lại).
- Trạng thái vị trí: `OPEN`, `PAUSED`, `CLOSED`; HR phụ trách chuyển qua lại, kèm lý do (lưu trong lịch sử trạng thái).
  Mở lại vị trí đã đóng làm hủy các case retention đang mở của lần đóng trước, vì thời hạn lưu trữ tính lại từ đầu.
- Mã: `api/positions.py` (`create_position`, `update_position`), `services/positions/`.
- Giao diện: `frontend/src/app/positions/` (`_components/CreatePositionDialog.tsx`, trang chi tiết `[id]/`).

## 2. Tiêu chí đánh giá (rubric)

Trạng thái phiên bản tiêu chí: `DRAFT` → `PENDING_HM_APPROVAL` → `APPROVED`, hoặc `REJECTED`; HM yêu cầu sửa thì quay về `DRAFT`.

1. **Tạo nháp**: AI đọc JD mới nhất và đề xuất tiêu chí (`POST /criteria/generate/{position_id}`), hoặc áp template từ thư viện rubric.
2. **HR chỉnh**: thêm/sửa/xóa tiêu chí, nhóm Bắt buộc / Ưu tiên. Trọng số hai nhóm mặc định 70/30 và phải cộng đủ 100%;
   trọng số các tiêu chí trong mỗi nhóm cũng phải đủ 100%. Có kiểm tra tiêu chí không công bằng (`require_fair_criteria`).
3. **Duyệt hai bước**: HR duyệt (gửi HM) → HM duyệt chuyên môn. Hai bước phải do **hai tài khoản khác nhau**.
4. **Duyệt thẳng**: Admin, HR Lead, hoặc HR phụ trách (phải tích "tự chịu trách nhiệm") duyệt luôn, bỏ bước HM.
5. Phiên bản đã duyệt bị khóa. Muốn đổi thì tạo phiên bản mới. Đổi JD làm tiêu chí cũ không còn khớp: phải tạo và duyệt tiêu chí cho JD mới.
   Không duyệt được khi vị trí đang có tác vụ xử lý CV.

Mã: `api/criteria.py`, `services/criteria/rules.py` (`criteria_decision`), `services/criteria/repository.py`, thư viện rubric ở `api/rubric_library.py`.

## 3. Nhận CV

Bốn kênh (chi tiết trong [ARCHITECTURE.md](ARCHITECTURE.md#kênh-nhận-cv)): HR tải lô trong ứng dụng, cổng `/apply`, API cho website ứng viên,
hộp thư Gmail. Giới hạn mặc định: PDF/DOCX/JPG/PNG, 10 MB/file, 50 file và 250 MB mỗi lô.

- Cổng công khai và API ngoài: kiểm tra rate limit, honeypot, đồng ý (consent) bắt buộc với đúng phiên bản thông báo, quét ClamAV trước khi lưu.
  Ứng viên nhận **mã rút đồng ý** hiển thị một lần; DB chỉ lưu băm. Xem [ADR 0003](adr/0003-consent-at-submission-no-consent-emails.md).
- Cùng file (SHA-256) nộp lại cho cùng vị trí không tạo hồ sơ thứ hai.
- Mỗi lần nhận tạo một tác vụ `CV_PROCESSING` trong `app_private.operations`.

## 4. Xử lý CV (worker)

`workers/processing/extraction.py`, cho từng tài liệu:

1. Đọc file: PDF/DOCX lấy text; PDF scan, ảnh và ảnh trong DOCX thì OCR (Tesseract). Ảnh mờ, độ phân giải thấp, quá nhiều trang
   hoặc file mã hóa → `NEEDS_HR_REVIEW` (HR xem lại, có nút "Xử lý lại CV").
2. **Che PII** (`services/intake/redaction.py`): tên, email, số điện thoại, ngày sinh, địa chỉ… trước khi lưu text và trước mọi lần gọi model.
   Danh tính ứng viên trích cục bộ, không gửi model. Xem [ADR 0002](adr/0002-redact-candidate-identity-before-model.md).
3. Lưu text đã che vào storage; trích profile (kinh nghiệm, học vấn, kỹ năng…).
4. Phát hiện trùng lặp trong vị trí và giữa các vị trí (`services/intake/cross_duplicates.py`).
5. Nếu vị trí đã có tiêu chí `APPROVED`, cùng tác vụ đó chạy luôn đánh giá và xếp hạng (bước 5).

Trạng thái tài liệu: `RECEIVED` → `PROCESSING` → `COMPLETED`, hoặc `NEEDS_HR_REVIEW` / `ERROR_UNSUPPORTED`.

## 5. Đánh giá và xếp hạng

`workers/processing/assessment.py`, `services/matching/`. HR cũng chạy lại được bằng tay (`POST /assessments/run/{position_id}`).

1. Tính **fingerprint** từ CV, profile, tiêu chí, cấu hình AI, các version prompt/rule/policy. Đã có kết quả cùng fingerprint thì dùng lại, không gọi model.
2. Chia CV thành đoạn; **rule tất định** quyết định kỹ năng, số năm, bằng cấp, chứng chỉ, ngoại ngữ.
3. **LLM fallback** chỉ cho tiêu chí rule chưa quyết định được, chỉ với các đoạn CV liên quan.
4. Kiểm tra trích dẫn khớp văn bản và số trang. Tính điểm, cổng tiêu chí bắt buộc và **độ phủ bằng chứng** (theo trọng số có bằng chứng tin cậy).
   Thiếu bằng chứng là `UNCLEAR` (cần HR xác minh), không phải "không đạt".
5. **Xếp hạng** (`workers/processing/ranking.py`): trạng thái tiêu chí bắt buộc → điểm → độ phủ. LTR (nếu bật `ACTIVE` và qua cổng) chỉ đổi thứ tự trong cùng nhóm.
   Thứ hạng là snapshot của lần chạy gần nhất.

Chi tiết công thức và cách đo ổn định: `doc/MATCHING_STABILITY.md`. Khi đổi rule, prompt hoặc công thức phải tăng version tương ứng
trong `core/config.py` ([CONFIG.md](CONFIG.md)).

## 6. HR xem xét hồ sơ

- Trang xếp hạng: `frontend/src/app/positions/[id]/applicants/`. Trang một ứng viên: `.../applicants/[applicantId]/` (bằng chứng bên cạnh CV,
  xác nhận/phản bác từng bằng chứng, profile, ghi chú riêng HR, cảnh báo trùng, lịch sử trạng thái).
- Trạng thái hồ sơ (`api/applications.py` `VALID_TRANSITIONS`, đồng bộ với `frontend/src/lib/applicationStatus.ts`):

| Từ | Sang |
|---|---|
| `NEW` | `IN_REVIEW`, `REJECTED_SCREENING` |
| `IN_REVIEW` | `SHORTLIST`, `REJECTED_SCREENING` |
| `SHORTLIST` | `IN_REVIEW`, `INTERVIEW`, `REJECTED_SCREENING` |
| `INTERVIEW` | `REJECTED_INTERVIEW`, `OFFERED` |
| `OFFERED` | `ACCEPTED` |

  `REJECTED_*` và `ACCEPTED` là trạng thái cuối. Loại hồ sơ cần lý do. Quyết định ngược với gợi ý của hệ thống có thể yêu cầu lý do override
  (`services/matching/override_rules.py`).
- Sau khi chuyển sang phỏng vấn hoặc loại, giao diện gợi ý thư tương ứng; HR xem lại trước khi gửi (`CANDIDATE_EMAIL_SEND_MODE=record` chỉ lưu lịch sử, không gửi).

## 7. Shortlist cho Hiring Manager

- HR chọn hồ sơ và chia sẻ cho HM của vị trí, chọn có cho xem CV hay chỉ tóm tắt (`api/shortlist.py`).
- HM xem trong trang Shortlist, gửi phản hồi. HR thu hồi được share.
- Đổi profile hoặc tiêu chí sau khi chia sẻ: HM vẫn chỉ thấy bản đã chia sẻ cho tới khi HR chia sẻ lại.

## 8. Phỏng vấn

- HR đặt lịch, mời người phỏng vấn, soạn phiếu câu hỏi; có file lịch `.ics` (`api/interviews.py`, `services/candidates/interview_calendar.py`).
- HM điền và nộp scorecard; HR mở lại được scorecard (`api/scorecards.py`).
- Kết quả dẫn tới `OFFERED` / `REJECTED_INTERVIEW`, rồi `ACCEPTED`.

## 9. Talent Pool

- Hồ sơ có đồng ý Talent Pool còn hạn (mặc định 60 tháng từ khi nhận hồ sơ) được dùng lại cho vị trí khác.
- HR quét pool cho một vị trí (tác vụ `TALENT_POOL_SCAN`, chỉ dùng rule, không gọi LLM) và mời ứng viên phù hợp.
- Ứng viên rút đồng ý bằng mã ở `/apply/withdraw`; rút đồng ý chặn dùng lại, không tự xóa hồ sơ gốc.
- Mã: `api/talent_pool.py`, `services/candidates/talent_pool*.py`; đặc tả `doc/phase3/P3-1_TALENT_POOL_SPEC.md`.

## 10. Lưu trữ và xóa dữ liệu (retention)

Làm **thủ công, từng hồ sơ** (`services/retention/retention.py`); không có job tự xóa hàng loạt.

1. Vị trí `CLOSED` đến hạn theo chính sách đã duyệt (`app_private.retention_policy_versions`) → tạo **case** cho từng hồ sơ
   (HR bấm tạo, hoặc chu kỳ retention nếu bật `RETENTION_SCHEDULER_ENABLED`; chu kỳ cũng gửi nhắc 30/15/7 ngày, không bao giờ tự xóa).
2. Người có quyền xác nhận hoặc hủy từng case; có thể giữ case (`ON_HOLD`) kèm số phê duyệt của Pháp chế.
3. Thực thi: cần mã OTP một lần gửi tới người xác nhận (`RETENTION_PURGE_REQUIRE_OTP`). Xóa file gốc và text trích xuất trong storage trước,
   rồi xóa dữ liệu suy ra từ ứng viên trong một transaction. Chỉ còn case, job và audit với mã ẩn danh.
4. Audit có chuỗi băm để phát hiện sửa đổi; Admin kiểm tra bằng `GET /v1/admin/audit/verify`.

Trạng thái case: `PENDING` → `SCHEDULED_FOR_DELETION` → `DELETED`, hoặc `CANCELLED`, `ON_HOLD`.
Vận hành: [RUNBOOK.md](RUNBOOK.md#retention), `DEPLOYMENT.md` mục Retention.
