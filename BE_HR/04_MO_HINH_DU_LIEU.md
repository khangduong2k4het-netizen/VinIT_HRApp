# Mô hình dữ liệu

Toàn bộ dữ liệu nghiệp vụ nằm trong schema **`app_private`** của PostgreSQL (77 bảng sau migration `00042`).
Danh sách cột trong tài liệu này được trích tự động từ `supabase/migrations/` (gồm cả các `ALTER TABLE … ADD COLUMN` sau đó);
khi cần chính xác kiểu dữ liệu và ràng buộc, đọc thẳng file migration.

## 1. Quy ước

| Quy ước | Chi tiết |
|---|---|
| Schema | `app_private`: không lộ qua API tự động của Supabase (chỉ `service_role` có quyền), backend truy cập trực tiếp |
| Khóa chính | UUID (`gen_random_uuid()` / `uuid-ossp`), trừ vài bảng tra cứu dùng mã chuỗi (`policy_version`, `template_code`) |
| Thời gian | `timestamptz`, cột `created_at` / `updated_at` |
| Trạng thái | Cột `TEXT` có ràng buộc `CHECK (… IN (…))`; danh sách giá trị trong [03_THIET_KE_KY_THUAT.md](03_THIET_KE_KY_THUAT.md#25-các-máy-trạng-thái-khác) |
| Lịch sử | Bảng `*_events` ghi lịch sử thay đổi (trạng thái vị trí, hồ sơ, tiêu chí, template, kiểm định…) |
| Xóa mềm / thu hồi | `revoked_at`, `withdrawn_at`, `removed_at` thay vì xóa dòng |
| Bí mật | Không lưu mật khẩu, token, khóa API dạng rõ: băm (`*_hash`) hoặc mã hóa Fernet (`*_ciphertext`) |
| Bảo vệ | Bật Row Level Security trên các bảng (24 migration có `ENABLE ROW LEVEL SECURITY`); audit chỉ cho thêm (trigger `audit_events_append_only`) |
| Extension | `pgcrypto`, `uuid-ossp`, `vector` (pgvector, cho semantic retrieval) |

## 2. Sơ đồ quan hệ (các bảng chính)

```mermaid
erDiagram
  departments ||--o{ positions : "thuộc"
  positions ||--o{ position_assignments : "gán người"
  positions ||--o{ jd_versions : "có"
  positions ||--o{ criteria_versions : "có"
  jd_versions ||--o{ criteria_versions : "dựa trên"
  criteria_versions ||--o{ criteria_items : "gồm"
  positions ||--o{ applications : "nhận"
  applications ||--|| application_identities : "danh tính"
  applications ||--o{ application_documents : "file CV"
  application_documents ||--o{ document_processing_runs : "lần xử lý"
  applications ||--o{ profile_versions : "profile"
  profile_versions ||--o{ profile_facts : "dữ kiện"
  applications ||--o{ application_status_events : "lịch sử"
  positions ||--o{ shortlist_shares : "chia sẻ"
  shortlist_shares ||--o{ shortlist_share_items : "gồm"
  shortlist_share_items ||--o{ shortlist_scorecards : "chấm"
  applications ||--o{ interview_sessions : "phỏng vấn"
  applications ||--o{ application_data_consents : "đồng ý"
  applications ||--o{ application_retention_cases : "retention"
  operations ||--o{ cv_batches : "xử lý"
```

## 3. Vòng đời dữ liệu của một hồ sơ

1. **Tạo**: `applications`, `application_identities`, `application_documents` (+ `cv_batch_items` hoặc `mailbox_attachments` / `public_intake_events` tùy kênh),
   `application_data_consents` nếu có đồng ý.
2. **Xử lý**: `document_processing_runs` (text đã che PII ở storage), `profile_versions` / `profile_facts`, `duplicate_signals`.
3. **Đánh giá**: `assessment_runs` → `criterion_assessment_results` → `evidence_items`; `ranking_items`.
4. **Quy trình**: `application_status_events`, `shortlist_share_items`, `shortlist_scorecards`, `interview_sessions`, `candidate_emails`, `application_private_notes`.
5. **Xóa** (retention): file trong storage và mọi dữ liệu suy ra từ ứng viên bị xóa; còn lại `application_retention_cases`, `deletion_jobs`,
   `deletion_events`, `audit_events` với **mã ẩn danh** (`application_opaque_id`).

## 4. Danh sách bảng

Cột được liệt kê tối đa 12 cột đầu; `…` nghĩa là còn cột khác.

### Tài khoản và phân quyền

| Bảng | Mục đích | Cột chính |
|---|---|---|
| `user_profiles` | Hồ sơ tài khoản nội bộ: tên hiển thị, ngôn ngữ, trạng thái, cờ mật khẩu tạm, mốc thu hồi token | `user_id`, `display_name`, `preferred_locale`, `account_status`, `created_at`, `updated_at`, `must_change_password`, `tokens_valid_after`, `email_verified_at` |
| `user_role_assignments` | Vai trò hệ thống của tài khoản (ADMIN, HR_LEAD, HR_RECRUITER, HIRING_MANAGER), có thu hồi | `assignment_id`, `user_id`, `role_code`, `granted_by`, `granted_at`, `revoked_at` |
| `local_credentials` | Mật khẩu băm scrypt cho chế độ `AUTH_BACKEND=local`, đếm lần sai, khóa tạm | `user_id`, `password_hash`, `password_updated_at`, `failed_attempts`, `locked_until` |
| `password_reset_tokens` | Token đặt lại mật khẩu / xác minh email (lưu băm) | `token_hash`, `user_id`, `expires_at`, `used_at`, `created_at`, `purpose` |
| `password_reset_requests` | Yêu cầu đặt lại mật khẩu hoặc cấp tài khoản chờ Admin duyệt | `request_id`, `user_id`, `email`, `reason`, `status`, `requested_at`, `requested_ip_hash`, `decided_by`, `decided_at`, `decision_note`, `kind`, `full_name` … |
| `admin_recovery_codes` | Mã khôi phục Admin một lần (lưu băm) | `code_id`, `user_id`, `code_hash`, `expires_at`, `failed_attempts`, `used_at`, `cancelled`, `created_at` |
| `account_initialization` | Một dòng duy nhất đánh dấu đã tạo Admin đầu tiên | `singleton`, `initialized_at`, `initialized_by` |
| `departments` | Phòng ban, mẫu mã vị trí và số thứ tự tiếp theo | `department_id`, `name`, `code_format`, `next_sequence`, `is_active`, `created_by`, `created_at`, `updated_at` |

### Vị trí, JD, tiêu chí

| Bảng | Mục đích | Cột chính |
|---|---|---|
| `positions` | Vị trí tuyển dụng: mã, tên, phòng ban, trạng thái, người phụ trách, cờ JD, bật nộp công khai, nội dung đăng tuyển | `position_id`, `position_code`, `title`, `job_family`, `org_unit`, `level`, `work_location`, `work_mode`, `employment_type`, `headcount`, `status`, `created_by` … |
| `position_assignments` | Gán người dùng vào vị trí với vai trò trên vị trí | `assignment_id`, `position_id`, `user_id`, `position_role`, `assigned_by`, `assigned_at`, `revoked_at` |
| `position_access_grants` | Quyền riêng lẻ trên vị trí (ví dụ xác nhận xóa) | `grant_id`, `position_id`, `user_id`, `permission_code`, `reason`, `granted_by`, `granted_at`, `revoked_at` |
| `position_status_events` | Lịch sử đổi trạng thái vị trí kèm lý do | `event_id`, `position_id`, `previous_status`, `new_status`, `changed_by`, `reason`, `changed_at` |
| `jd_versions` | Các phiên bản JD của vị trí | `jd_version_id`, `position_id`, `version_number`, `content_text`, `language_code`, `content_hash`, `created_by`, `created_at` |
| `criteria_versions` | Phiên bản bộ tiêu chí: gắn JD, trạng thái duyệt, trọng số hai nhóm, người duyệt HR/HM | `criteria_version_id`, `position_id`, `jd_version_id`, `version_number`, `origin`, `status`, `mandatory_weight_total`, `nice_to_have_weight_total`, `assessment_policy_version`, `approved_by_hr`, `approved_by_hm`, `approved_by_hr_at` … |
| `criteria_items` | Từng tiêu chí: nhóm, trọng số, từ khóa bằng chứng, `requirement_spec` cho rule | `criterion_id`, `criteria_version_id`, `name`, `description`, `category`, `weight_in_group`, `expected_evidence_keywords`, `evidence_guidance`, `jd_reference_text`, `display_order`, `created_at`, `requirement_spec` … |
| `criteria_approval_events` | Lịch sử duyệt / yêu cầu sửa tiêu chí | `event_id`, `criteria_version_id`, `reviewed_by`, `reviewer_role`, `decision`, `comment`, `decided_at` |
| `job_families` | Nhóm nghề trong thư viện rubric | `job_family_id`, `code`, `name`, `description`, `status`, `display_order`, `created_by`, `created_at`, `updated_at` |
| `rubric_templates` | Template rubric theo nhóm nghề và cấp bậc | `template_id`, `job_family_id`, `title`, `level_band`, `status`, `created_by`, `created_at`, `updated_at` |
| `rubric_template_versions` | Phiên bản template (DRAFT / PUBLISHED / ARCHIVED), có thể kèm JD mẫu | `template_version_id`, `template_id`, `version_number`, `status`, `mandatory_weight_total`, `nice_to_have_weight_total`, `change_note`, `created_by`, `published_by`, `published_at`, `archived_at`, `created_at` … |
| `rubric_template_items` | Tiêu chí trong template | `template_item_id`, `template_version_id`, `name`, `description`, `category`, `weight_in_group`, `expected_evidence_keywords`, `evidence_guidance`, `display_order`, `created_at`, `updated_at`, `requirement_spec` |
| `rubric_template_review_events` | Lịch sử xuất bản / lưu trữ / yêu cầu sửa template | `event_id`, `template_version_id`, `reviewed_by`, `decision`, `comment`, `decided_at` |

### Nhận và xử lý CV

| Bảng | Mục đích | Cột chính |
|---|---|---|
| `applications` | Hồ sơ ứng tuyển: vị trí, nguồn (kênh), trạng thái, tài khoản ứng viên (nếu có) | `application_id`, `position_id`, `source_code`, `application_status`, `created_by`, `created_at`, `updated_at`, `candidate_account_id` |
| `application_identities` | Danh tính ứng viên trích cục bộ (tên, email, điện thoại); không gửi model | `identity_id`, `application_id`, `display_name`, `email`, `phone`, `updated_at` |
| `application_documents` | File CV: đường dẫn storage, loại, kích thước, SHA-256, trạng thái xử lý | `document_id`, `application_id`, `document_type`, `bucket`, `storage_path`, `original_filename`, `mime_type`, `size_bytes`, `position_fingerprint`, `file_processing_status`, `processing_error`, `created_at` … |
| `document_processing_runs` | Mỗi lần xử lý một file: loại trích xuất, phiên bản bộ xử lý, đường dẫn text đã che PII, chất lượng OCR | `run_id`, `document_id`, `operation_id`, `extraction_type`, `processor_version`, `status`, `error_code`, `extracted_text_storage_path`, `created_at`, `ocr_mean_confidence`, `image_quality` |
| `profile_versions` | Phiên bản profile trích từ CV (LLM hoặc HR sửa) | `profile_version_id`, `application_id`, `source_document_id`, `version_number`, `extraction_config`, `status`, `created_at`, `created_by` |
| `profile_facts` | Từng dữ kiện profile (kinh nghiệm, học vấn, kỹ năng…) kèm trang và độ tin cậy | `fact_id`, `profile_version_id`, `fact_type`, `fact_value`, `source_page_number`, `confidence` |
| `cv_batches` | Lô CV HR tải lên: số file, dung lượng, tiến độ | `batch_id`, `position_id`, `uploaded_by`, `operation_id`, `status`, `total_files`, `total_size_bytes`, `processed_files`, `failed_files`, `created_at`, `completed_at` |
| `cv_batch_items` | Từng file trong lô: kết quả kiểm tra, hồ sơ tạo ra | `batch_item_id`, `batch_id`, `original_filename`, `declared_mime_type`, `detected_mime_type`, `size_bytes`, `validation_result`, `error_code`, `application_id`, `created_at` |
| `duplicate_signals` | Cảnh báo trùng lặp trong cùng vị trí | `signal_id`, `position_id`, `application_id_1`, `application_id_2`, `signal_type`, `confidence`, `detector_version`, `review_status`, `reviewed_by`, `reviewed_at`, `created_at` |
| `cross_position_duplicates` | Cảnh báo trùng lặp giữa các vị trí | `signal_id`, `application_id_1`, `application_id_2`, `fingerprint_1`, `fingerprint_2`, `signal_type`, `confidence`, `detector_version`, `review_status`, `reviewed_by`, `reviewed_at`, `created_at` |
| `application_private_notes` | Ghi chú riêng của HR trên hồ sơ | `note_id`, `application_id`, `created_by`, `content`, `created_at` |
| `application_status_events` | Lịch sử trạng thái hồ sơ kèm snapshot gợi ý AI và thông tin override | `event_id`, `application_id`, `previous_status`, `new_status`, `changed_by`, `reason_code`, `note`, `changed_at`, `ai_assessment_id`, `ai_matching_status`, `ai_matching_score`, `ai_evidence_coverage` … |
| `public_intake_events` | Nhật ký nộp qua cổng công khai (IP đã băm) cho rate limit | `event_id`, `ip_hash`, `position_id`, `outcome`, `created_at` |
| `intake_clients` | Khóa API của website ứng viên bên ngoài (lưu băm + tiền tố) | `client_id`, `name`, `key_hash`, `key_prefix`, `created_by`, `created_at`, `last_used_at`, `revoked_at` |
| `mailbox_accounts` | Hộp thư Gmail đã kết nối (refresh token mã hóa) | `account_id`, `provider`, `email_address`, `refresh_token_ciphertext`, `history_id`, `watch_expires_at`, `status`, `last_error`, `last_sync_at`, `connected_by`, `connected_at`, `updated_at` |
| `mailbox_messages` | Thư đến có CV: người gửi, tiêu đề, gợi ý vị trí, quyết định của HR | `message_id`, `account_id`, `provider_message_id`, `internet_message_id`, `thread_id`, `from_address`, `from_name`, `to_addresses`, `subject`, `received_at`, `status`, `match_method` … |
| `mailbox_attachments` | File đính kèm của thư, liên kết hồ sơ tạo ra | `attachment_id`, `message_id`, `filename`, `mime_type`, `size_bytes`, `content_sha256`, `storage_path`, `status`, `reject_reason`, `application_id`, `created_at` |

### Tác vụ nền

| Bảng | Mục đích | Cột chính |
|---|---|---|
| `operations` | Hàng đợi tác vụ (`capability`, trạng thái, `worker_token`, heartbeat, số lần thử, snapshot cấu hình AI) | `operation_id`, `capability`, `status`, `requested_by`, `correlation_id`, `idempotency_key`, `error_code`, `error_message`, `created_at`, `started_at`, `completed_at`, `position_id` … |
| `operation_recovery_events` | Lịch sử khôi phục tác vụ bị bỏ dở | `event_id`, `operation_id`, `recovered_at` |

### Đánh giá, xếp hạng, AI

Các bảng lưu kết quả JD–CV matching (đánh giá, kết quả từng tiêu chí, bằng chứng, xếp hạng, embedding, LTR) thuộc phần của bên **AI Core** nên không liệt kê ở đây; truy cập qua các endpoint `/v1/assessments/*` (xem [05_API.md](05_API.md#414-đánh-giá-và-xếp-hạng)).

| Bảng | Mục đích | Cột chính |
|---|---|---|
| `evidence_signoffs` | HR xác nhận / phản bác bằng chứng | `signoff_id`, `result_id`, `application_id`, `position_id`, `criterion_id`, `verdict`, `reason_code`, `note`, `reviewed_by`, `created_at` |
| `ai_policy_versions` | Chính sách dùng AI (nhà cung cấp được phép, có cho API ngoài không) | `policy_version`, `allowed_providers`, `data_handling_rules`, `external_api_allowed`, `training_opt_out`, `status`, `approved_by`, `created_at` |
| `ai_configuration_versions` | Cấu hình AI do Admin chọn (provider, model, endpoint, API key mã hóa) | `config_id`, `provider`, `model_name`, `model_version`, `deployment_mode`, `ai_policy_version`, `status`, `enabled_at`, `disabled_at`, `created_at`, `api_base`, `temperature_default` … |

### Shortlist, phỏng vấn, thư

| Bảng | Mục đích | Cột chính |
|---|---|---|
| `shortlist_shares` | Lần chia sẻ shortlist cho HM (có cho xem CV không, trạng thái) | `share_id`, `position_id`, `created_by`, `shared_with`, `note`, `status`, `allow_cv_view`, `created_at`, `revoked_at` |
| `shortlist_share_items` | Hồ sơ trong một lần chia sẻ, kèm assessment tại thời điểm chia sẻ | `share_item_id`, `share_id`, `position_id`, `application_id`, `assessment_id`, `ranking_item_id`, `created_at` |
| `shortlist_feedback` | Phản hồi của HM | `feedback_id`, `share_id`, `application_id`, `feedback_from`, `content`, `created_at` |
| `shortlist_scorecards` | Scorecard phỏng vấn của người chấm: khuyến nghị, điểm mạnh, lo ngại, hạn nộp | `scorecard_id`, `share_id`, `share_item_id`, `position_id`, `application_id`, `assessment_id`, `criteria_version_id`, `reviewer_user_id`, `status`, `overall_recommendation`, `strengths`, `concerns` … |
| `shortlist_scorecard_criteria` | Điểm từng tiêu chí trong scorecard | `scorecard_criterion_id`, `scorecard_id`, `criterion_id`, `rating`, `evidence_assessment`, `comment`, `updated_at` |
| `interview_sessions` | Phiên phỏng vấn: vòng, thời gian, hình thức, link/địa điểm, ghi chú câu hỏi | `session_id`, `application_id`, `position_id`, `round_no`, `title`, `session_status`, `starts_at`, `ends_at`, `format`, `location_or_link`, `prep_notes`, `created_by` … |
| `interview_panelists` | Người tham gia phỏng vấn | `session_id`, `user_id`, `panel_role`, `added_by`, `created_at` |
| `email_templates` | Mẫu thư cho ứng viên | `template_code`, `name`, `subject_template`, `body_template`, `updated_by`, `updated_at` |
| `candidate_emails` | Thư đã soạn / lưu / gửi cho ứng viên | `email_id`, `application_id`, `position_id`, `template_code`, `trigger_source`, `from_address`, `reply_to_address`, `to_address`, `subject`, `body`, `status`, `error_code` … |

### Ứng viên, đồng ý, Talent Pool

| Bảng | Mục đích | Cột chính |
|---|---|---|
| `application_data_consents` | Đồng ý xử lý dữ liệu theo mục đích (THIS_POSITION, TALENT_POOL), phiên bản thông báo, rút đồng ý (mã lưu băm) | `consent_id`, `application_id`, `purpose`, `notice_version`, `channel`, `granted_at`, `withdrawn_at`, `withdrawn_by`, `evidence`, `withdrawal_token_hash` |
| `talent_pool_marks` | HR đánh dấu hồ sơ vào Talent Pool | `mark_id`, `application_id`, `marked_by`, `marked_at`, `reason_code`, `removed_at` |
| `candidate_accounts` | Tài khoản ứng viên đăng nhập Google trên `/apply` | `account_id`, `google_sub`, `email`, `display_name`, `phone`, `email_verified_at`, `notice_version`, `consent_at`, `last_login_at`, `created_at` |
| `candidate_sessions` | Phiên đăng nhập của ứng viên (lưu băm) | `session_hash`, `account_id`, `expires_at`, `revoked_at`, `created_at` |

### Chất lượng AI

| Bảng | Mục đích | Cột chính |
|---|---|---|
| `quality_inspections` | Phiếu kiểm định một assessment do HR Lead lấy mẫu | `inspection_id`, `assessment_id`, `position_id`, `reasons`, `policy_version`, `status`, `assigned_to`, `revision`, `verdict`, `created_at`, `completed_at` |
| `quality_inspection_events` | Lịch sử thao tác trên phiếu kiểm định | `event_id`, `inspection_id`, `actor_id`, `action`, `created_at` |
| `quality_flags` | Lỗi được gắn trong kiểm định | `flag_id`, `inspection_id`, `category`, `criterion_result_id`, `note`, `created_at` |
| `quality_markers` | Mốc sự kiện trên biểu đồ chất lượng (ví dụ đổi model) | `marker_id`, `occurred_on`, `title`, `note`, `created_by`, `created_at` |

### Retention và audit

| Bảng | Mục đích | Cột chính |
|---|---|---|
| `retention_policy_versions` | Chính sách lưu trữ đã duyệt (số tháng sau khi đóng, số tháng khi có đồng ý) | `policy_version`, `retention_months`, `trigger_event`, `status`, `approved_by`, `created_at`, `retention_months_without_consent` |
| `application_retention_cases` | Case xóa từng hồ sơ: hạn, trạng thái, người xác nhận, mã ẩn danh | `retention_case_id`, `application_id`, `policy_version`, `position_closed_at`, `due_date`, `status`, `confirmed_by`, `confirmed_at`, `created_at`, `position_id`, `application_opaque_id`, `cancel_reason` … |
| `retention_holds` | Giữ case (lý do, số phê duyệt Pháp chế) | `hold_id`, `retention_case_id`, `reason_code`, `legal_approval_reference`, `hold_until`, `created_by`, `created_at`, `released_by`, `released_at`, `release_reason` |
| `retention_notifications` | Nhắc hạn 30/15/7 ngày | `notification_id`, `position_id`, `position_closed_at`, `due_date`, `milestone_days`, `recipient_user_id`, `channel`, `status`, `open_case_count`, `error_code`, `created_at`, `sent_at` … |
| `retention_purge_challenges` | OTP xác nhận thực thi xóa (lưu băm) | `challenge_id`, `retention_case_id`, `user_id`, `code_hash`, `channel`, `attempts`, `expires_at`, `consumed_at`, `created_at` |
| `deletion_jobs` | Lần thực thi xóa: số file, dữ liệu đã xóa, kết quả | `job_id`, `retention_case_id`, `status`, `files_deleted`, `data_deleted`, `result_summary`, `error`, `created_at`, `completed_at`, `application_opaque_id` |
| `deletion_events` | Bằng chứng đã xóa, chỉ giữ mã ẩn danh | `event_id`, `application_opaque_id`, `confirmed_by`, `policy_version`, `confirmed_at`, `completed_at`, `result` |
| `audit_events` | Nhật ký audit có chuỗi băm | `event_id`, `actor_user_id`, `action_type`, `object_type`, `object_id`, `position_id`, `outcome`, `correlation_id`, `metadata`, `created_at`, `chain_sequence`, `previous_event_hash` … |

## 5. Lưu trữ file (ngoài DB)

| Nơi | Nội dung |
|---|---|
| `STORAGE_BACKEND=local` | Thư mục `LOCAL_STORAGE_PATH` (Docker: volume `cv_storage`) |
| `STORAGE_BACKEND=supabase` | Bucket private `cv-originals` (file gốc) và `cv-extracted-text` (text đã che PII), truy cập bằng service role |

Text trích xuất lưu theo thư mục token của từng lần chạy; bản hiện hành là `document_processing_runs.extracted_text_storage_path`.
HR/HM xem CV gốc qua link ký có hạn ngắn.

## 6. Migration

- 42 file `00001_` … `00042_` trong `supabase/migrations/`, áp theo **thứ tự tên file**.
- File mới đặt tên `YYYYMMDDHHMMSS_ten_ngan.sql` (giờ UTC); CI chặn tên sai hoặc tiền tố trùng (`scripts/ci/check_migration_names.sh`).
- Viết sao cho chạy lại được (`IF NOT EXISTS`); không sửa migration đã merge.
- Áp trên máy: `cd backend && python scripts/setup_local_db.py` (thêm `--database hra_local_test` cho CSDL test).
