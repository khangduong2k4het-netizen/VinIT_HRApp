# Đóng góp mã

Tài liệu dành cho người tiếp nhận dự án. Thư mục `doc/` chứa tài liệu thiết kế gốc và **giữ nguyên, không sửa**. Tài liệu mới đặt trong `docs/`.

## Migration database

- File nằm trong `supabase/migrations/` và được áp dụng **theo thứ tự tên file**.
- Các file cũ `00001_` … `00042_` giữ nguyên tên.
- **File mới** đặt tên `YYYYMMDDHHMMSS_ten_ngan.sql`: giờ UTC, chữ thường, nối bằng dấu gạch dưới. Ví dụ: `20261204093000_add_interview_rooms.sql`. Có thể dùng `supabase migration new ten_ngan`.
- Lý do: hai nhánh làm song song không thể chọn trùng số (từng xảy ra với `00041`).
- CI chạy `scripts/ci/check_migration_names.sh` để chặn tên sai hoặc tiền tố trùng.
- Viết migration sao cho chạy lại được (`IF NOT EXISTS`, ràng buộc thêm trong khối `DO`). Không sửa migration đã được merge; muốn thay đổi thì thêm file mới.
- Áp dụng trên máy:
  - CSDL chính: `cd backend && .venv/Scripts/python.exe scripts/setup_local_db.py`
  - CSDL test: thêm `--database hra_local_test`

## Kiểm tra trước khi mở PR

Backend (chạy trong `backend/`):

```bash
python -m ruff check app tests scripts      # quy tắc trong backend/pyproject.toml
python -m ruff format app tests scripts     # định dạng; CI chạy --check
python -m pytest -q                         # cần TEST_DATABASE_URL trỏ tới CSDL tên kết thúc bằng _test
```

Nên chạy một lần `git config blame.ignoreRevsFile .git-blame-ignore-revs` để `git blame` bỏ qua commit chỉ định dạng.
Trên Windows nên thêm `--basetemp=C:/t1 -p no:cacheprovider` để không vượt giới hạn độ dài đường dẫn.
**Không chạy hai lệnh pytest cùng lúc trên một CSDL test**: các fixture xóa sạch bảng trước mỗi test.

Frontend (chạy trong `frontend/`):

```bash
npm run type-check && npm run lint && npm run test:unit && npm run build
```

Nếu đổi model request/response của API hoặc biến trong `config.py`, chạy thêm (CI kiểm tra cả hai):

```bash
cd backend && python scripts/export_openapi.py && cd ../frontend && npm run gen:types   # openapi.json + src/types/api.gen.ts
cd backend && python scripts/generate_config_doc.py                                    # docs/CONFIG.md
```

## Thêm một endpoint

1. Đặt vào router đúng khu vực trong `backend/app/api/` (router mới thì đăng ký trong `api/__init__.py`; đường dẫn cố định phải
   đăng ký trước đường dẫn có tham số cùng prefix, xem chú thích trong file).
2. Viết `def` đồng bộ, trừ khi endpoint gọi LLM trực tiếp. Truy vấn SQL viết bằng `text(...)` và tham số `:ten`, không ghép chuỗi.
3. **Kiểm tra quyền trước mọi thứ khác**, bằng các hàm trong [PERMISSIONS.md](PERMISSIONS.md#hàm-kiểm-tra-chính). Thêm một dòng vào bảng quyền nếu là hành động mới.
4. Logic dài đặt trong `services/<khu vực>/`, truy vấn dùng lại đặt trong `repository.py` của khu vực.
5. Thay đổi dữ liệu thì ghi audit (`services/audit.py`), không đưa tên, email, nội dung CV vào metadata audit.
6. Khai báo `response_model` để OpenAPI và kiểu frontend có đủ thông tin.
7. Thông báo lỗi cho người dùng viết tiếng Việt; lỗi tiếng Anh hiện ra giao diện thì thêm vào `frontend/src/i18n/serverMessages.ts`.
8. Test trong `backend/tests/`: test thuần (không DB) chạy ở CI; test tích hợp cần `TEST_DATABASE_URL`.

## Thêm một trang

1. Tạo `frontend/src/app/<đường dẫn>/page.tsx`. Gọi API qua module trong `src/lib/api/` (thêm hàm vào file của khu vực), dùng kiểu từ `src/types`.
2. Trang dài thì tách: dữ liệu và polling ở `hooks/`, giao diện ở `_components/` cạnh `page.tsx`.
3. Dùng `useAsync` cho tải dữ liệu, `errorMessage()` (`src/lib/errors.ts`) cho thông báo lỗi, `useConfirm()` cho hộp xác nhận.
4. Chuỗi giao diện bọc `t("…")` và thêm bản tiếng Anh; màu dùng token theme (xem hai mục dưới).
5. Thêm mục vào thanh bên (`src/components/layout/Sidebar.tsx`) nếu cần, với điều kiện vai trò phù hợp. Ẩn nút chỉ là tiện lợi; quyền thật kiểm tra ở backend.
6. Test UI (`frontend/tests/*.test.cjs`) đọc mã nguồn bằng `readSource()` hoặc nạp hàm thuần bằng `loadTs()` (`tests/helpers/source.cjs`).
   Đăng ký file test mới trong script `test:unit` của `package.json`.

## Quy trình PR

1. Tạo nhánh từ `main`. Mỗi PR một chủ đề; không gộp refactor với tính năng mới.
2. Chạy các kiểm tra ở trên. Thay đổi chạm luồng chính (tạo vị trí, tải CV, duyệt tiêu chí, shortlist) thì thử trên trình duyệt
   với tài khoản test cục bộ.
3. Chỉ di chuyển file thì dùng `git mv` và không sửa nội dung trong cùng commit, để Git nhận ra đổi tên.
4. Không commit bí mật (`backend/.env`, khóa, token), CV thật hay dữ liệu cá nhân. Chỉ dùng CV tổng hợp.
5. Không sửa thư mục `doc/` (tài liệu gốc). Không sửa migration đã merge.
6. Quyết định thiết kế quan trọng thì thêm ADR trong [adr/](adr/).

## Đa ngôn ngữ (i18n)

Giao diện có tiếng Việt (mặc định) và tiếng Anh. Mã nằm trong `frontend/src/i18n/`.

- **Khóa chính là câu tiếng Việt.** Viết chuỗi giao diện bằng tiếng Việt và bọc trong `t("…")` lấy từ `useI18n()`. Ở chế độ tiếng Việt, `t()` trả lại đúng chuỗi đó.
- **Bản tiếng Anh** thêm vào `en.json` với dạng `"câu tiếng Việt": "English sentence"`. Không có file `vi.json`.
- **Truyền tham số** bằng `{0}`, `{1}`: `t("Hồ sơ {0}/{1} trong hàng đợi đang xem", index, total)`. Không ghép chuỗi đã dịch với biến.
- **Khóa phải là chuỗi viết thẳng** trong lời gọi `t("…")`. Không viết `t(bien)`, `t(cond ? a : b)` hay `t(\`…${x}\`)` vì test không đọc được và sẽ không báo thiếu. Cần chọn giữa hai câu thì viết `cond ? t("A") : t("B")`.
- **Test** `frontend/tests/i18n.test.cjs` quét mọi file `.ts`/`.tsx` trong `src/` (trừ `src/i18n/`) và báo các khóa `t("…")` chưa có trong `en.json`.
- **Ngày giờ** dùng `dateLocale` từ `useI18n()` (`vi-VN` / `en-US`), ví dụ `toLocaleString(dateLocale)`.
- **Thông báo lỗi từ backend** (tiếng Anh) được đổi sang tiếng Việt qua `serverMessages.ts` (`localizeServerMessage`). Lỗi mới mà người dùng sẽ thấy thì thêm vào bảng ở đó.
- **Không dịch dữ liệu do người dùng nhập** (tên vị trí, JD, nội dung CV, ghi chú). `t()` chỉ dùng cho chuỗi cố định của giao diện.
- **Ngôn ngữ đã chọn** lưu trong `localStorage` (`hra_locale`) và chỉ `I18nProvider` được ghi khóa này.
- `en.json` hiện là một file. Nếu sau này tách theo khu vực thì giữ nguyên dạng khóa tiếng Việt để test vẫn chạy.

## Màu sắc

- Trong `sx`, dùng token của theme (`frontend/src/lib/theme.ts`) thay vì mã hex: `primary.main`, `secondary.main`, `text.primary`, `text.secondary`, `text.muted`, `success.main`, `warning.main`, `error.main`, `background.default` / `paper` / `subtle` / `muted` / `tint`, `divider`.
- Cần màu mới dùng ở nhiều nơi thì thêm vào palette trong `theme.ts` (khai báo kiểu ở đầu file) thay vì lặp mã hex.

## Quy ước chung

- Trang lớn tách theo mẫu: dữ liệu và polling ở `hooks/`, giao diện ở `_components/` cạnh `page.tsx`. Test UI đọc `page.tsx` kèm hai thư mục này (`tests/helpers/source.cjs`).
- Mỗi PR một chủ đề. Không gộp refactor với tính năng mới.
