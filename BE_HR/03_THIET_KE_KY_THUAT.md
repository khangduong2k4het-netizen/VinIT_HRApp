# Thiết kế kỹ thuật

Mô tả cách hệ thống thực hiện các chức năng trong [PRD](01_PRD.md): luồng nghiệp vụ, máy trạng thái, xử lý CV, che PII, matching,
AI, email, Talent Pool, retention. Đường dẫn mã tính từ `backend/app/` (backend) hoặc `frontend/src/` (frontend).

## 1. Nguyên tắc thiết kế

1. **AI chỉ gợi ý.** Không đường code nào để worker hay model đổi `application_status`. Mọi thay đổi trạng thái do người có quyền thực hiện và ghi audit.
2. **Chỉ gửi text đã che PII** cho LLM.
3. **Kiểm tra quyền ở backend**, ngay đầu mỗi endpoint. Frontend chỉ ẩn/hiện theo cờ backend trả về.
4. **Ghi audit** mọi thay đổi dữ liệu, không đưa tên, email, nội dung CV vào metadata audit.

## 2. Luồng nghiệp vụ và trạng thái

### 2.1 Vị trí

| Trạng thái | Ý nghĩa |
|---|---|
| `OPEN` | Đang tuyển, nhận CV |
| `PAUSED` | Tạm dừng |
| `CLOSED` | Đóng; mốc tính thời hạn lưu trữ |

HR phụ trách chuyển qua lại tự do, kèm lý do (`position_status_events`). Mở lại vị trí đã đóng hủy các case retention đang mở của lần đóng trước.
Mã vị trí sinh theo `departments.code_format` (ví dụ `REQ-IT-{SEQ:000}`). Mã: `api/positions.py`, `services/positions/`.

### 2.2 Tiêu chí (criteria version)

```mermaid
stateDiagram-v2
  [*] --> DRAFT: AI tạo nháp / áp template
  DRAFT --> PENDING_HM_APPROVAL: HR duyệt
  PENDING_HM_APPROVAL --> APPROVED: HM duyệt (tài khoản khác HR)
  PENDING_HM_APPROVAL --> DRAFT: HM yêu cầu sửa
  DRAFT --> APPROVED: Duyệt thẳng (Admin / HR Lead / HR tự chịu trách nhiệm)
  DRAFT --> REJECTED
  PENDING_HM_APPROVAL --> REJECTED
  APPROVED --> [*]: khóa, muốn đổi thì tạo phiên bản mới
```

Ràng buộc kiểm tra trong `services/criteria/rules.py` (`criteria_decision`):

- Tổng trọng số nhóm Bắt buộc + Ưu tiên = 100% (mặc định 70/30); trọng số trong mỗi nhóm = 100%.
- Tiêu chí không được dựa trên thuộc tính được bảo vệ (`require_fair_criteria`, `services/matching/criteria_fairness.py`).
- Phiên bản tiêu chí gắn với một phiên bản JD; JD mới làm tiêu chí cũ hết hiệu lực.
- Không duyệt khi vị trí đang có tác vụ xử lý CV.

Mỗi tiêu chí (`criteria_items`) có: tên, mô tả, nhóm (`MUST_HAVE` = Bắt buộc / `NICE_TO_HAVE` = Ưu tiên), trọng số trong nhóm, từ khóa bằng chứng,
hướng dẫn bằng chứng, trích dẫn JD và `requirement_spec` (dạng có cấu trúc cho rule: số năm, bằng cấp, kỹ năng, ngoại ngữ…).

### 2.3 Tài liệu CV

```mermaid
stateDiagram-v2
  [*] --> RECEIVED
  RECEIVED --> PROCESSING
  PROCESSING --> COMPLETED
  PROCESSING --> NEEDS_HR_REVIEW: mờ, DPI thấp, quá nhiều trang, bị mã hóa
  PROCESSING --> ERROR_UNSUPPORTED
  NEEDS_HR_REVIEW --> PROCESSING: HR bấm Xử lý lại CV
```

### 2.4 Hồ sơ ứng tuyển

```mermaid
stateDiagram-v2
  [*] --> NEW
  NEW --> IN_REVIEW
  NEW --> REJECTED_SCREENING
  IN_REVIEW --> SHORTLIST
  IN_REVIEW --> REJECTED_SCREENING
  SHORTLIST --> IN_REVIEW
  SHORTLIST --> INTERVIEW
  SHORTLIST --> REJECTED_SCREENING
  INTERVIEW --> REJECTED_INTERVIEW
  INTERVIEW --> OFFERED
  OFFERED --> ACCEPTED
  REJECTED_SCREENING --> [*]
  REJECTED_INTERVIEW --> [*]
  ACCEPTED --> [*]
```

- Ma trận chuyển ở `api/applications.py` (`VALID_TRANSITIONS`), đồng bộ với `frontend/src/lib/applicationStatus.ts`.
- Loại hồ sơ cần mã lý do. Mỗi lần đổi ghi `application_status_events` kèm snapshot gợi ý AI lúc đó (trạng thái, điểm, độ phủ).
- Quyết định ngược với gợi ý (ví dụ shortlist hồ sơ AI xếp `NO_MATCH`) ghi `override_direction` và lý do (`services/matching/override_rules.py`).

### 2.5 Các máy trạng thái khác

| Đối tượng | Trạng thái |
|---|---|
| Tác vụ (`operations`) | `PENDING` → `PROCESSING` → `COMPLETED` / `PARTIALLY_COMPLETED` / `FAILED` |
| Lô CV (`cv_batches`) | `PENDING` → `PROCESSING` → `COMPLETED` / `FAILED` |
| Kết quả tiêu chí | `STRONG_MATCH`, `MATCH`, `UNCLEAR`, `NO_MATCH` |
| Bằng chứng | `PENDING`, `VERIFIED`, `FAILED`, `MANUAL_FIX`; HR ký xác nhận `CONFIRMED` / `DISPUTED` (`evidence_signoffs`) |
| Trùng lặp | `PENDING` → `CONFIRMED_DUPLICATE` / `FALSE_POSITIVE` / `DISMISSED` |
| Shortlist share | `ACTIVE` / `REVOKED` |
| Scorecard | `NOT_STARTED` → `IN_PROGRESS` → `SUBMITTED`; khuyến nghị `STRONG_YES` / `YES` / `NO` / `STRONG_NO` |
| Thư ứng viên | `DRAFT`, `RECORDED`, `SENT`, `FAILED`, `CANCELLED` |
| Template rubric | `DRAFT` → `PUBLISHED` → `ARCHIVED` |
| Kiểm định chất lượng | `PENDING` → `IN_REVIEW` → `COMPLETED`; kết luận `CORRECT` / `ISSUES_FOUND` |
| Case retention | `PENDING` → `SCHEDULED_FOR_DELETION` → `DELETED`, hoặc `CANCELLED`; có thể giữ (`retention_holds`) |
| Yêu cầu đặt lại mật khẩu | `PENDING` → `APPROVED` / `REJECTED` / `EXPIRED` |
| Hộp thư Gmail | `ACTIVE` / `ERROR` / `DISCONNECTED` |

## 3. Nhận CV

| Kênh | Endpoint | Kiểm soát |
|---|---|---|
| HR tải lô | `POST /v1/applications/upload-batch/{position_id}` | Quyền HR trên vị trí; giới hạn loại file, 10 MB/file, 50 file, 250 MB/lô; kiểm tra MIME thật |
| Cổng `/apply` | `POST /v1/public/positions/{position_code}/apply` | Vị trí bật `public_apply_enabled`; consent đúng phiên bản (409 nếu sai); honeypot; rate limit theo IP băm có muối, khóa advisory theo IP; giới hạn body trước khi đọc; ClamAV |
| API ngoài | `POST /v1/intake/positions/{position_code}/applications` | Header `X-Intake-Key` (DB lưu băm + tiền tố); consent kèm thời điểm; ClamAV |
| Gmail | Pub/Sub → `workers/mail_listener.py` | Tài khoản Gmail do Admin kết nối, refresh token mã hóa; thư được gợi ý vị trí, HR xác nhận ở `/mail-triage` |

Chung cho mọi kênh: tính SHA-256 file, cùng file cho cùng vị trí không tạo hồ sơ mới; lưu file gốc vào storage; tạo tác vụ `CV_PROCESSING`.

## 4. Xử lý CV (`workers/processing/extraction.py`)

1. **Đọc file**: PDF có text (đọc trực tiếp), DOCX (text + ảnh nhúng), PDF scan và ảnh JPG/PNG (OCR Tesseract, ngôn ngữ `OCR_LANGUAGES`).
2. **Cổng chất lượng ảnh**: số trang > `MAX_DOCUMENT_PAGES` (20), DPI < `OCR_MIN_DPI` (150), độ nét < `OCR_MIN_SHARPNESS`,
   ảnh quá lớn (`OCR_MAX_IMAGE_PIXELS`) hoặc file mã hóa → `NEEDS_HR_REVIEW`. Lưu `ocr_mean_confidence`, `image_quality` để HR xem.
3. **Danh tính** (tên, email, điện thoại) trích **cục bộ** vào `application_identities`, không gửi model.
4. **Che PII** (`services/intake/redaction.py`): xóa nguyên dòng có nhãn nhạy cảm (họ tên, email, điện thoại, ngày sinh, tuổi, giới tính,
   tình trạng hôn nhân, quốc tịch, tôn giáo, sức khỏe, địa chỉ, lương, CCCD/hộ chiếu…), che email/số điện thoại/tên ứng viên trong text tự do.
   Đây là **best effort**: không bảo đảm ẩn danh tuyệt đối, vẫn cần model nội bộ và chặn egress.
5. **Lưu text đã che** vào storage (thư mục theo token của lần chạy), tham chiếu trong `document_processing_runs`.
6. **Trích profile** bằng LLM trên text đã che (`llm_client.extract_candidate_profile`) → `profile_versions` + `profile_facts`
   (kinh nghiệm, học vấn, kỹ năng, chứng chỉ, ngoại ngữ, kèm số trang). HR sửa được, mỗi lần sửa tạo phiên bản mới.
7. **Trùng lặp**: trong vị trí (`duplicate_signals`) và giữa các vị trí (`cross_position_duplicates`).
8. Nếu vị trí có tiêu chí `APPROVED`: chạy đánh giá và xếp hạng ngay trong cùng tác vụ.

## 5. Đánh giá và xếp hạng (JD–CV matching)

JD–CV matching (đánh giá CV theo từng tiêu chí, tính điểm, xếp hạng) do bên **AI Core** phụ trách; tài liệu này chỉ ghi các endpoint HRApp dùng.

| Endpoint | Dùng để làm gì |
|---|---|
| `POST /v1/assessments/run/{position_id}` | Chạy đánh giá các hồ sơ của vị trí theo bộ tiêu chí đã duyệt, rồi làm mới xếp hạng (chạy nền) |
| `POST /v1/assessments/ranking/generate/{position_id}` | Tạo lại snapshot xếp hạng cho vị trí |
| `GET /v1/assessments/ranking/latest/{position_id}` | Lấy bảng xếp hạng mới nhất của vị trí |
| `GET /v1/assessments/{assessment_id}` | Xem kết quả đánh giá một hồ sơ (từng tiêu chí, kèm trích dẫn) |
| `POST /v1/assessments/results/{result_id}/signoff` | HR xác nhận / phản bác kết quả một tiêu chí |
| `GET /v1/assessments/applications/{application_id}/signoffs` | Xem các xác nhận của HR cho một hồ sơ |

## 6. Cấu hình AI (`services/ai/ai_config.py`, `api/admin.py`)

- Admin tạo **phiên bản cấu hình AI** (`ai_configuration_versions`): nhà cung cấp, model, endpoint, nhiệt độ; chỉ một phiên bản `ACTIVE`.
- Endpoint và model phải nằm trong danh sách cho phép do người vận hành đặt (`LLM_ALLOWED_API_BASES`, `LLM_ALLOWED_MODELS`), không sửa được từ giao diện.
- `ALLOW_EXTERNAL_API=false` (mặc định): chỉ cho endpoint địa chỉ private/loopback; bật thì bắt buộc HTTPS.
- API key nhập từ giao diện được mã hóa Fernet bằng `AI_CONFIG_ENCRYPTION_KEY`; chỉ hiện gợi ý `••••` + 4 ký tự cuối.
- Mỗi tác vụ lưu snapshot cấu hình AI lúc chạy (`operations.ai_config_snapshot`).
- `LLM_PROVIDER=mock`: AI giả lập có sẵn cho dev/test, bị chặn ngoài `development`/`testing`.
- Langfuse (tắt mặc định) chỉ gửi metadata; gửi nội dung prompt bị chặn ở production.

## 7. Shortlist, phỏng vấn, thư

- **Shortlist** (`api/shortlist.py`): HR tạo share cho HM của vị trí, mỗi share gồm các hồ sơ kèm assessment tại thời điểm chia sẻ.
  `allow_cv_view=false` chỉ hiện tóm tắt (không email/điện thoại/CV/bằng chứng chi tiết). HM gửi phản hồi; HR thu hồi.
- **Phỏng vấn** (`api/interviews.py`): phiên phỏng vấn theo vòng, người phỏng vấn, link/địa điểm, ghi chú câu hỏi; xuất `.ics`.
- **Scorecard** (`api/scorecards.py`): HM chấm từng tiêu chí và khuyến nghị tổng; HR mở lại kèm lý do.
- **Thư ứng viên** (`api/candidate_emails.py`): mẫu thư có biến (`email_templates`); giao diện gợi ý thư sau khi đổi trạng thái;
  `CANDIDATE_EMAIL_SEND_MODE=record` chỉ lưu lịch sử (`RECORDED`), chế độ gửi thật dùng SMTP.

## 8. Talent Pool và đồng ý (`api/talent_pool.py`, `services/candidates/talent_pool*.py`)

- Khi nộp qua `/apply` hoặc API ngoài có tích đồng ý: tạo hai bản ghi `application_data_consents` (`THIS_POSITION`, `TALENT_POOL`)
  với `notice_version`, kênh, thời điểm; sinh **mã rút đồng ý** 64 ký tự trả về một lần, DB chỉ lưu SHA-256.
- Hồ sơ HR tự tải lên hoặc nhận từ email **không** tự có đồng ý Talent Pool.
- Quét pool cho vị trí: tác vụ `TALENT_POOL_SCAN`, chỉ chạy rule tất định (không LLM), kết quả để HR chọn mời.
- Rút đồng ý (`/apply/withdraw` hoặc HR ghi nhận): đặt `withdrawn_at`, chặn dùng lại; không xóa hồ sơ gốc.
- Đổi câu chữ thông báo: tăng `CONSENT_NOTICE_VERSION` (frontend `lib/publicApply.ts`) và `PUBLIC_INTAKE_NOTICE_VERSION` (backend), triển khai cùng lúc.

## 9. Retention và xóa dữ liệu (`services/retention/`)

1. Chính sách đã duyệt nằm trong `retention_policy_versions` (số tháng sau khi đóng vị trí; số tháng tối đa khi có đồng ý Talent Pool).
2. Khi vị trí `CLOSED` tới hạn: tạo **case** cho từng hồ sơ (HR bấm, hoặc chu kỳ retention nếu bật; chu kỳ gửi nhắc 30/15/7 ngày, **không tự xóa**).
3. Người có quyền xác nhận hoặc hủy từng case; có thể giữ kèm số phê duyệt của Pháp chế.
4. Thực thi xóa: OTP một lần gửi người xác nhận (`retention_purge_challenges`, 10 phút, tối đa 5 lần). Xóa file trong storage trước
   (`retention/storage.py`), rồi xóa dữ liệu suy ra trong một transaction. Chỉ còn case, job, `deletion_events` với **mã ẩn danh**.
5. Không có job xóa hàng loạt tự động.

## 10. Audit (`services/audit.py`)

- Mỗi sự kiện: người làm, hành động, đối tượng, vị trí, kết quả, `correlation_id`, metadata (không chứa PII/nội dung CV).
- **Chuỗi băm**: `chain_sequence`, `previous_event_hash`, `event_hash` do trigger DB tính. `GET /v1/admin/audit/verify` tính lại và báo vị trí đứt chuỗi.
- Đây là tamper-evidence, không chống được người có quyền superuser DB; cần thêm sao lưu/WORM nếu Pháp chế yêu cầu.

## 11. Tài khoản

| Chức năng | Cách làm |
|---|---|
| Admin đầu tiên | `/bootstrap` với `ADMIN_BOOTSTRAP_TOKEN`, chỉ một lần (`account_initialization`) |
| Tạo tài khoản | Admin tạo với mật khẩu tạm (phải đổi khi đăng nhập), hoặc người dùng đăng ký và xác minh email (nếu bật) |
| Quên mật khẩu | Link qua email (`password_reset_tokens`), hoặc gửi yêu cầu cho Admin duyệt (`password_reset_requests`) |
| Khóa đăng nhập | Đếm lần sai, khóa tạm (`local_credentials.failed_attempts`, `locked_until`) |
| Khôi phục Admin | Admin khác, trang `/admin-recovery` (khóa máy chủ hoặc mã qua email), hoặc lệnh `scripts/reset_admin_password.py` |
| Thu hồi phiên | Đổi/đặt lại mật khẩu cập nhật `tokens_valid_after` |

## 12. Frontend

- **Gọi API**: chỉ qua `lib/api/<khu vực>.ts`; `client.ts` gắn token từ `localStorage`, chuẩn hóa lỗi; `errorMessage()` lấy thông báo lỗi.
- **Kiểu dữ liệu**: `types/api.gen.ts` sinh từ `frontend/openapi.json` (`npm run gen:types`); CI kiểm tra khớp backend.
- **Trang lớn**: `page.tsx` mỏng, dữ liệu và polling ở `hooks/`, giao diện ở `_components/`.
- **Dùng chung**: `useAsync` (tải dữ liệu), `useConfirm()` (hộp xác nhận), Sidebar theo vai trò.
- **i18n**: khóa là câu tiếng Việt trong `t("…")`, bản dịch ở `i18n/en.json`; test báo khóa thiếu. Lỗi backend dịch qua `serverMessages.ts`.
- **Màu**: token theme (`primary.main`, `text.muted`, `background.subtle`…) thay vì mã hex.

## 13. Xử lý lỗi

- Backend trả `{"detail": "..."}` với mã HTTP chuẩn (400/401/403/404/409/413/422/429/503). Thông điệp cho người dùng viết tiếng Việt;
  thông điệp tiếng Anh hiện ra giao diện được dịch ở frontend.
- Handler trong `main.py`: lỗi nghiệp vụ (`HRAException`) trả mã và `code` tương ứng; lỗi validate (422) chỉ trả câu chung, không lặp lại
  dữ liệu gửi lên (tránh lộ mật khẩu/token).
- Worker: lỗi từng tài liệu không làm hỏng cả lô (`PARTIALLY_COMPLETED`); lỗi được ghi `error_code`.
