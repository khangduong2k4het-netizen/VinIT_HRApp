# Rà soát trước khi triển khai VPS — nhánh freebuff và khoảng cách 304 commit

> Ngày rà soát: 2026-11-29. Nhánh: `arena/ea6e2570-vinit-hrapp`.
>
> **CẬP NHẬT 2026-11-29 (sau khi VPS chạy `ba4b574`):** phần 2 và 5 dưới đây là
> ảnh chụp trước khi deploy. Thực tế đã khác — xem mục 7 ở cuối tài liệu.
> Tài liệu này trả lời đúng một câu hỏi: **trước khi đẩy code lên VPS, còn gì chưa xong?**
> Không mục nào ở đây được coi là "đã xong" chỉ vì test xanh trên máy.

---

## 1. Nhánh freebuff: đã tích hợp xong, không còn gì để làm

Kiểm bằng git, không bằng trí nhớ:

| Kiểm tra | Kết quả |
|---|---|
| `git rev-list --count HEAD..origin/freebuff/1434fda45407dc1a68600843` | **0** — freebuff không có commit nào mà HEAD chưa có |
| merge-base HEAD và freebuff | `b7fb4a6` = **chính đầu freebuff** ⇒ freebuff là tổ tiên của HEAD |
| Commit mới trên freebuff sau mốc gộp `3d4ccff` | **không có** |
| Tệp freebuff có mà HEAD không có | **0** |
| `origin/integrate/freebuff-ux` | đã gộp trọn, 0 commit thiếu |

**Khác biệt 44 tệp giữa freebuff và HEAD đều là thay đổi có chủ ý của nhánh này**, mỗi
thay đổi truy được về một commit:

- `backend/app/api/careers_intake.py` (13 dòng freebuff bị thay) → `0ab7dcb` (email thật,
  nhãn thật, consent 12 tháng), `4ee3363` (giữ `test_environment`), `409650b` (consent chỉ
  cho hồ sơ ứng viên tự nộp, không cho Gmail).
- `backend/app/services/deterministic_matching.py` (+249) → `0d630db` (B3: sinh thuật ngữ
  từ mô tả tiêu chí thay vì tên tiêu chí).
- `frontend/src/app/careers/page.tsx` → `0ab7dcb`, `551c654` (form mở được trên HTTP).

Không có đoạn nào của freebuff bị merge nuốt mất. Việc "kiểm tra nhánh freebuff để tích hợp"
**đã hoàn tất từ trước** (merge `3d4ccff`); rà soát này xác nhận lại bằng số liệu.

---

## 2. Khoảng cách thật với VPS: 304 commit, 29 migration

Đây mới là phần đáng lo, và nó **không liên quan đến freebuff**.

Theo `doc/PENDING_DEPLOYMENT.md`, VPS đang chạy commit `40e5e21` (rules v1.4). So với HEAD:

| Hạng mục | Số lượng |
|---|---|
| Commit | **304** |
| Tệp thay đổi | **558** (+68.851 / −1.888) |
| Migration cần áp | **29** (`00014` → `00042`) |

Theo thư mục: frontend 203, backend 157, doc 135, migration 29, script 6.

`40e5e21` là tổ tiên của HEAD ⇒ deploy là **fast-forward**, không cần merge, rollback về
`40e5e21` là khả thi.

---

## 3. Rủi ro số một: migration `00035` xoá sạch dữ liệu

`supabase/migrations/00035_purge_test_cv_jd_data.sql` là migration **xoá dữ liệu**, 42 lệnh
`DELETE`, đứng giữa `00034` và `00036` theo thứ tự tên tệp. Nó xoá: applications, documents,
profile versions/facts, assessment runs, ranking, shortlist, interviews, **positions, JD
versions, criteria versions/items, audit_events**, và reset chuỗi mã vị trí về `1`.

Nó giữ lại: tài khoản, user profiles, phòng ban, job family, rubric library, cấu hình AI.

**Hai lớp bảo vệ, đã kiểm chứng bằng thực nghiệm:**

1. Migration yêu cầu schema `app_backup_20261119` và `live == backup` từng bảng. Trên DB
   trắng (không có schema đó) nó **dừng ngay, không xoá gì**. Đã chạy thử trên PostgreSQL
   16 cục bộ: `ERROR: relation "app_backup_20261119.applications" does not exist`, và
   `positions`/`criteria_items` còn nguyên.
2. `scripts/deploy.sh` **không bao giờ tự áp migration**. Khi hash thư mục migration đổi nó
   `exit 2` và yêu cầu `--migrations-verified`.

**Nhưng:** nếu ai đó áp 29 migration còn lại bằng công cụ "apply all", trên một project
Supabase **có** schema backup đó, `00035` sẽ chạy thật và xoá sạch dữ liệu nghiệp vụ.
Đây là kịch bản thảm hoạ duy nhất trong danh sách này.

**Việc phải làm:** áp `00014` → `00042` **trừ `00035`**, và ghi rõ ngoại lệ này trong biên
bản deploy. `scripts/test-db.sh` đã bỏ qua `00035` bằng đúng lý do này — dùng cùng danh sách.

---

## 4. Những gì đã kiểm chứng được (chạy thật, không chỉ đọc code)

| Kiểm tra | Kết quả |
|---|---|
| Backend `pytest` toàn bộ (có PostgreSQL 16 + pgvector dựng trong sandbox) | **993 passed, 0 skipped** |
| Integration test riêng | **94 passed** — cùng con số job CI chạy |
| `tsc --noEmit` | sạch |
| Frontend unit | **261 passed** |
| i18n | pass |
| `npm run build` (production) | **thành công** |
| Migration `00014`→`00042` trên DB trắng | **0 lỗi**, 68 bảng `app_private` |
| CI run `46231456146` | 3/3 job xanh (FE, BE unit, BE integration) |

Không có phụ thuộc Python mới, không có gói npm mới, không có biến môi trường mới nào bắt
buộc phải thêm khi deploy. `MIN_EVIDENCE_COVERAGE` vẫn là biến cũ, mặc định `0.7`.

---

## 5. Thứ tự triển khai đề xuất

1. **Sao lưu** DB Supabase trước khi làm bất cứ điều gì.
2. Dừng/drain `hra-backend` (worker chạy trong cùng process) để không có operation
   `PENDING`/`PROCESSING` — `00035` và các bước deploy đều không an toàn khi worker đang ghi.
3. Áp migration `00014` → `00042`, **bỏ qua `00035`**. Kiểm sau khi áp: bảng
   `hr_criterion_verdicts` tồn tại; `assessment_runs_matching_status_check` có chứa
   `CV_UNREADABLE`.
4. `bash scripts/deploy.sh --branch arena/ea6e2570-vinit-hrapp --migrations-verified`
   (phải có `--migrations-verified`, nếu không script dừng ở bước 3 đúng như thiết kế).
5. Kiểm `/health/ready` = 200, database `connected`; mở frontend cổng 3005.
6. Smoke test đường mới: upload một CV ngắn (một dòng) → phải **chấm được**, không bị gắn
   `CV_UNREADABLE`; mở một hồ sơ → mở hộp thoại kết luận tiêu chí → điểm phải đổi.

Bước 6 là bước dễ bỏ qua nhất và cũng là bước chứng minh 5 commit gần nhất thật sự chạy
trên môi trường đích.

---

## 6. Những gì tài liệu này KHÔNG chứng minh

- Chưa có xác nhận VPS thật sự đang ở `40e5e21` — con số này lấy từ `doc/PENDING_DEPLOYMENT.md`
  (snapshot 2026-11-07/11-11), không phải đo trực tiếp. **Phải chạy `git rev-parse HEAD` trên
  VPS trước khi tin.**
- Chưa chạy migration trên Supabase thật, chỉ trên PostgreSQL 16 cục bộ.
- Các extension `uuid-ossp`/`pgcrypto` trong sandbox là stub do môi trường thiếu; trên
  Supabase chúng có thật, nên phần này không phải rủi ro — nhưng cũng không phải bằng chứng.
- Chưa chạy E2E trên môi trường đích. CI xanh không thay thế smoke test bước 6.

---

## 7. Cập nhật sau khi VPS chạy `ba4b574` (2026-11-29)

VPS đã chạy `ba4b574` — đúng HEAD của nhánh. Nhưng khi kiểm database Supabase
thật (`myrymlqdbyqmpynesiwk`) thì **migration `00042` chưa được áp**: lịch sử
migration dừng ở `20261122033943 interview_notifications_00041`, và DB có 67
bảng thay vì 68.

### Hậu quả đo được, không phải suy đoán

Dựng lại đúng trạng thái đó trên PostgreSQL 16 cục bộ (áp `00001`→`00041`, bỏ
`00042`) rồi chạy `test_phase1_integration.py`:

| Trạng thái DB | Kết quả |
|---|---|
| Thiếu `00042` (giống VPS) | **17 failed, 78 passed** |
| Sau khi áp `00042` | **95 passed, 0 failed** |

Lỗi gốc trong log: `psycopg2.errors.UndefinedTable: relation
"app_private.hr_criterion_verdicts" does not exist`, nổi lên thành
`error Operation failed error_type=RuntimeError` — **cả lượt chấm điểm của
chiến dịch thất bại**, không chỉ một hồ sơ.

Ba hỏng hóc cụ thể trên VPS khi thiếu `00042`:

1. **Dashboard và hàng đợi việc trả 500.** `app/api/dashboard.py:98` tham chiếu
   `hr_criterion_verdicts` trong `_load_dashboard` → ảnh hưởng `/dashboard/summary`,
   `/dashboard/work-queue`, `/dashboard/position/{id}`. Đây là trang chính HR mở
   đầu tiên mỗi ngày. Đã kiểm bằng câu SQL tương đương trên DB thiếu bảng:
   `ERROR: relation "app_private.hr_criterion_verdicts" does not exist`.
2. **Chấm điểm hỏng hoàn toàn.** Mọi lần chạy assessment đều đi qua bảng này.
3. **Ghi `CV_UNREADABLE` bị CHECK constraint chặn** — `assessment_runs` chỉ cho 4
   giá trị cũ, nên nhánh "CV không đọc được" (một trong những thứ nhánh này sửa)
   không ghi được.

### Đã làm

Áp `00042` lên Supabase thật bằng hai migration, **chỉ thêm, không xoá gì**:

- `hr_criterion_verdicts_00042` (20261129083030) — `CREATE TABLE`
- `hr_criterion_verdicts_00042_complete` (20261129083049) — 3 index, 4 check
  constraint, FK `reviewed_by → auth.users`, RLS, GRANT cho `service_role`,
  và nới `assessment_runs_matching_status_check` để nhận `CV_UNREADABLE`

Xác minh sau khi áp: bảng tồn tại, 4 index, 4 check constraint,
`matching_status_constraint` có `CV_UNREADABLE`, và câu SQL dashboard chạy được
(trả 14 kết quả tiêu chí, 14 chờ duyệt).

**Lưu ý về cách áp:** `00042` được tách làm hai bản vì connector Supabase chạy
từng câu một. Bản đầu thiếu `NOT NULL` trên `machine_outcome`, FK `reviewed_by`,
và vài index/constraint; bản thứ hai bổ sung cho khớp đúng file gốc trong repo.
Nội dung cuối cùng khớp `supabase/migrations/00042_hr_criterion_verdicts.sql`.
Lần sau nên dùng Supabase CLI (`supabase db push`) để chạy nguyên file, tránh
phải vá từng câu.

### Còn phải làm

Bản sửa này chỉ đúng **schema**. Code đã chạy trên VPS sẽ không tự khoẻ lại —
cần **restart backend** (`pm2 restart hra-backend`) để nạp lại kết nối, rồi
lặp lại smoke test ở mục 5 bước 6: upload một CV một dòng, phải chấm được chứ
không bị gắn `CV_UNREADABLE`.

Hai assessment run hiện có trong DB (`COMPLETED` / `NEEDS_HR_VERIFICATION`) là
kết quả từ code cũ. Nếu chúng chạy trên code mới thì sẽ hỏng — cần chấm lại để
kiểm tra đường mới thật sự chạy được.
