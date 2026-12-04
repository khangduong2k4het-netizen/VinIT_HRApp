# Phân quyền

Ai được làm gì, và kiểm tra nằm ở đâu trong mã. Quyền luôn được kiểm tra ở **backend**; frontend chỉ ẩn/hiện nút
theo các cờ backend trả về (ví dụ `can_update_status`, `can_view_cv`).

## Ba lớp quyền

1. **Vai trò hệ thống** (`app_private.user_role_assignments.role_code`): `ADMIN`, `HR_LEAD`, `HR_RECRUITER`, `HIRING_MANAGER`.
   Một tài khoản có thể giữ nhiều vai trò. Vai trò bị thu hồi có `revoked_at`.
2. **Vai trò trên vị trí** (`app_private.position_assignments.position_role`): `HR_RECRUITER`, `HR_LEAD`, `HIRING_MANAGER`.
   Người không phải ADMIN/HR Lead chỉ thấy vị trí mình được gán.
3. **Quyền riêng lẻ** (`app_private.position_access_grants.permission_code`), ví dụ `CONFIRM_DELETION` cho retention,
   và **chia sẻ shortlist** (`shortlist_shares`) cho Hiring Manager xem từng hồ sơ.

Tài khoản phải ở trạng thái `ACTIVE` và đã đổi mật khẩu tạm (`core/security.py`: `get_active_user`, `get_current_user`).

### Vai trò toàn cục

`ADMIN` và `HR_LEAD` là **vai trò toàn cục**: thấy và quản lý mọi vị trí (`core/access.py`: `GLOBAL_ROLES`, `is_global`).
Nhiều truy vấn SQL viết lại điều kiện này dạng `role_code IN ('ADMIN', 'HR_LEAD')`; khi đổi quy tắc phải sửa cả những chỗ đó
(tìm `'ADMIN', 'HR_LEAD'` trong `backend/app`).

## Hàm kiểm tra chính

| Hàm | File | Cho phép |
|---|---|---|
| `has_role`, `is_global`, `is_admin`, `require_global` | `core/access.py` | Vai trò hệ thống; toàn cục = ADMIN hoặc HR_LEAD |
| `require_admin_role` | `core/permissions.py` | Chỉ ADMIN (dependency FastAPI) |
| `check_position_access(position_id, user, required_roles=...)` | `core/permissions.py` | Toàn cục, hoặc được gán trên vị trí (với `required_roles`, vai trò gán phải khớp; `HR_RECRUITER` chấp nhận cả `HR_LEAD`). Không có `required_roles` thì quyền riêng lẻ (grant) cũng được |
| `can_update_application_status` | `core/permissions.py` | Toàn cục, hoặc HR_RECRUITER/HR_LEAD gán trên vị trí. Đây là định nghĩa "HR phụ trách vị trí" dùng ở nhiều nơi |
| `application_access` | `core/permissions.py` | Một hồ sơ: HR phụ trách đầy đủ; HM chỉ khi hồ sơ nằm trong shortlist đang hiệu lực chia sẻ cho mình; xem CV cần share có `allow_cv_view` |
| `criteria_decision` | `services/criteria/rules.py` | Các bước duyệt tiêu chí (xem dưới) |
| `can_view_retention`, `can_confirm_retention` | `services/retention/retention.py` | Retention (xem dưới) |
| `position_owner.*` | `services/positions/position_owner.py` | Người phụ trách vị trí và cờ JD |

## Bảng vai trò × hành động

✓ = được; "gán" = phải được gán trên vị trí đó; — = không.

| Hành động | ADMIN | HR_LEAD | HR_RECRUITER | HIRING_MANAGER | Mã |
|---|---|---|---|---|---|
| Quản lý tài khoản, vai trò, yêu cầu đặt lại mật khẩu | ✓ | — | — | — | `api/account_admin.py`, `api/reset_requests.py` |
| Cấu hình AI, sức khỏe worker, kiểm tra audit | ✓ | — | — | — | `api/admin.py` |
| Quản lý đơn vị/phòng ban | ✓ | — | — | — | `api/departments.py` |
| Kết nối / ngắt / đồng bộ hộp thư Gmail | ✓ | — | — | — | `api/mailbox.py` |
| Xem thư CV đến, gán thư vào vị trí | ✓ | ✓ | thư của vị trí được gán | — | `api/mailbox.py` `_require_message_access` |
| Tạo vị trí | ✓ (giao cho một Recruiter) | ✓ (giao cho một Recruiter) | ✓ (tự làm người phụ trách) | — | `api/positions.py` `create_position` |
| Sửa vị trí, đổi trạng thái mở/tạm dừng/đóng | ✓ | ✓ | gán | — | `update_position` |
| Đổi người phụ trách vị trí | ✓ | ✓ | — | — | `PUT /positions/{id}/owner` |
| Yêu cầu sửa JD / gỡ cờ JD | ✓ | ✓ | — | — | `jd-flag/request`, `DELETE jd-flag` |
| Tạo phiên bản JD | ✓ | ✓ | gán | — | `jd-versions` |
| Tạo tiêu chí nháp bằng AI, sửa tiêu chí/trọng số | ✓ | ✓ | gán | — | `api/criteria.py` |
| Duyệt tiêu chí bước HR (gửi HM) | ✓ | ✓ | gán | — | `criteria_decision` |
| Duyệt chuyên môn / yêu cầu sửa (bước HM) | — | — | — | gán | `criteria_decision` |
| Duyệt thẳng, bỏ qua HM | ✓ | ✓ | gán, phải tích "tự chịu trách nhiệm" | — | `criteria_decision`, `approve_criteria` |
| Tải CV, chạy đánh giá, xem xếp hạng | ✓ | ✓ | gán | — | `api/applications.py`, `api/assessments.py` |
| Đổi trạng thái hồ sơ ứng viên | ✓ | ✓ | gán | — | `can_update_application_status` |
| Xem hồ sơ ứng viên | ✓ | ✓ | gán | hồ sơ được chia sẻ | `application_access` |
| Xem CV gốc và bằng chứng | ✓ | ✓ | gán | khi share cho phép xem CV | `application_access` |
| Ghi chú riêng của HR | — (trừ khi cũng là HR) | ✓ | gán | — | `application_access.can_manage_hr_notes` |
| Chia sẻ / thu hồi shortlist cho HM | ✓ | ✓ | gán | — | `api/shortlist.py` `_require_hr` |
| Gửi phản hồi trên shortlist | — | — | — | người nhận share | `api/shortlist.py` |
| Đặt lịch phỏng vấn, sửa phiếu câu hỏi | ✓ | ✓ | gán | — | `api/interviews.py` |
| Điền và nộp scorecard phỏng vấn | — | — | — | gán | `api/scorecards.py` |
| Gửi thư cho ứng viên | ✓ | ✓ | gán | — | `api/candidate_emails.py` |
| Sửa mẫu thư | ✓ | ✓ | — | — | `api/candidate_emails.py` |
| Thư viện rubric: xem | ✓ | ✓ | ✓ | — | `api/rubric_library.py` `LIBRARY_READERS` |
| Thư viện rubric: quản lý nhóm nghề | ✓ | ✓ | — | — | `FAMILY_MANAGERS` |
| Thư viện rubric: soạn template | — | ✓ | ✓ (chỉ bản nháp của mình) | — | `TEMPLATE_EDITORS` |
| Thư viện rubric: xuất bản / lưu trữ template | — | ✓ | — | — | `api/rubric_library.py` |
| Talent Pool: quét, mời ứng viên cho vị trí | ✓ | ✓ | gán | — | `api/talent_pool.py` |
| Talent Pool: ghi nhận ứng viên rút đồng ý | ✓ | ✓ (hoặc HR_LEAD gán) | — | — | `api/talent_pool.py` |
| Báo cáo vận hành, chất lượng AI | ✓ (mọi vị trí) | ✓ (mọi vị trí) | vị trí được gán | — | `api/analytics.py` `has_any_hr_scope` |
| Kiểm định chất lượng (inspection) | — | ✓ (hệ thống hoặc gán) | — | — | `api/quality.py` |
| Retention: xem case của vị trí | ✓ | ✓ | gán | — | `can_view_retention` |
| Retention: xác nhận, gửi OTP, thực thi xóa | ✓ | ✓ (hoặc HR_LEAD gán) | chỉ khi có grant `CONFIRM_DELETION`/`RETENTION_CONFIRM` | — | `can_confirm_retention` |
| Retention: chạy chu kỳ thủ công | ✓ | ✓ | — | — | `POST /retention/cycle/run` |

Bảng tóm tắt những đường chính. Khi thêm endpoint, đọc kiểm tra quyền trong chính endpoint đó; một số endpoint có điều kiện
phụ (ví dụ vị trí phải đang mở, share phải còn hiệu lực).

## Quy tắc đặc biệt

- **Hai tài khoản khác nhau** cho hai bước duyệt tiêu chí (HR rồi HM), trừ đường duyệt thẳng. Người tạo vị trí, người phụ trách và
  Hiring Manager của vị trí cũng phải là các tài khoản khác nhau (`create_position`).
- **Người phụ trách vị trí** (`positions.owner_user_id`) luôn giữ một gán `HR_RECRUITER` đang hiệu lực trên vị trí. Recruiter tạo vị trí
  thì tự là người phụ trách; ADMIN/HR Lead phải chọn một Recruiter đang hoạt động.
- **Cờ JD** (một cờ mỗi vị trí, lịch sử trong `audit_events`):
  - `EDITED_BY_LEAD`: người khác người phụ trách lưu JD mới; mất khi người phụ trách bấm "đã xem".
  - `CHANGE_REQUESTED`: HR Lead yêu cầu người phụ trách sửa JD; mất khi có phiên bản JD mới.
- **HM chỉ xem bản assessment đã được chia sẻ.** Sau khi đổi profile hoặc tiêu chí, HR phải chia sẻ lại. Chế độ "chỉ tóm tắt" không lộ
  email, số điện thoại, CV hay bằng chứng chi tiết. Link CV đã ký còn dùng được tối đa khoảng 10 phút sau khi thu hồi.
- **Thu hồi vai trò HR/HM** ở trang quản trị cũng thu hồi các gán vị trí tương ứng; cấp lại vai trò không tự khôi phục gán cũ.
- **AI không tự ra quyết định tuyển dụng.** Không endpoint nào để AI đổi trạng thái hồ sơ; mọi thay đổi trạng thái do người có quyền thực hiện
  và ghi audit.
