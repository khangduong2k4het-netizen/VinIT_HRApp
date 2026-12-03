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
python -m pytest -q                         # cần TEST_DATABASE_URL trỏ tới CSDL tên kết thúc bằng _test
```

Trên Windows nên thêm `--basetemp=C:/t1 -p no:cacheprovider` để không vượt giới hạn độ dài đường dẫn.
**Không chạy hai lệnh pytest cùng lúc trên một CSDL test**: các fixture xóa sạch bảng trước mỗi test.

Frontend (chạy trong `frontend/`):

```bash
npm run type-check && npm run lint && npm run test:unit && npm run build
```

## Quy ước

- Chuỗi giao diện viết tiếng Việt và bọc trong `t("…")`. Bản tiếng Anh thêm vào `frontend/src/i18n/en.json`; test sẽ báo nếu thiếu khóa.
- Mỗi PR một chủ đề. Không gộp refactor với tính năng mới.
