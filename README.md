# VinUni HRApp — hỗ trợ sàng lọc CV

Ứng dụng giúp bộ phận Nhân sự VinUniversity quản lý vị trí tuyển dụng, duyệt tiêu chí đánh giá, xử lý CV và xem xếp hạng gợi ý,
cùng cổng ứng tuyển công khai cho ứng viên. **AI chỉ gợi ý**: không tự shortlist, loại hay đổi trạng thái ứng viên; mọi quyết định do HR
và Hiring Manager thực hiện ([ADR 0004](docs/adr/0004-ai-advises-humans-decide.md)).

- **Frontend:** Next.js 15 + MUI, tiếng Việt và tiếng Anh (`frontend/`).
- **Backend:** FastAPI + PostgreSQL (pgvector tùy chọn), worker xử lý CV chạy trong process API (`backend/`).
- **Migration:** `supabase/migrations/`. Xác thực bằng Supabase Auth hoặc chế độ `local` không cần Supabase.

## Chạy nhanh trên máy

Không cần Supabase hay dịch vụ AI thật (dùng AI giả lập): làm theo [LOCAL_DEV.md](LOCAL_DEV.md). Tóm tắt:

```bash
# Backend (cần Python 3.11+, PostgreSQL 16 + pgvector)
cd backend
python -m venv .venv
.venv/Scripts/pip install -e ".[dev]"                               # macOS/Linux: .venv/bin/pip
.venv/Scripts/python scripts/setup_local_db.py --admin-url "postgresql://postgres:<mật khẩu>@127.0.0.1:5432/postgres" --write-env
.venv/Scripts/uvicorn app.main:app --port 8000

# Frontend
cd frontend
npm ci && npm run dev                                               # http://localhost:3000
```

Sau đó mở `http://localhost:3000/bootstrap` để tạo Admin đầu tiên bằng `ADMIN_BOOTSTRAP_TOKEN` trong `backend/.env`.

Kiểm tra trước khi mở PR: [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md#kiểm-tra-trước-khi-mở-pr).

## Tài liệu

| Tài liệu | Nội dung |
|---|---|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Thành phần, worker, hai chế độ xác thực, kênh nhận CV, cấu trúc thư mục |
| [docs/DOMAIN_FLOWS.md](docs/DOMAIN_FLOWS.md) | Luồng nghiệp vụ: vị trí → tiêu chí → CV → đánh giá → shortlist → phỏng vấn → retention |
| [docs/PERMISSIONS.md](docs/PERMISSIONS.md) | Vai trò và quyền, hàm kiểm tra trong mã |
| [docs/CONFIG.md](docs/CONFIG.md) | Toàn bộ biến môi trường (sinh từ `config.py`) |
| [docs/RUNBOOK.md](docs/RUNBOOK.md) | Vận hành: khôi phục Admin, worker kẹt, chạy lại xử lý, retention, đổi khóa |
| [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md) | Test, migration, i18n, thêm endpoint/trang, quy trình PR |
| [docs/adr/](docs/adr/) | Các quyết định thiết kế quan trọng |
| [LOCAL_DEV.md](LOCAL_DEV.md) | Chạy trên máy không cần Supabase |
| [DEPLOYMENT.md](DEPLOYMENT.md), [doc/VPS_DEPLOYMENT.md](doc/VPS_DEPLOYMENT.md) | Triển khai, migration, giám sát worker |
| `doc/` | Tài liệu thiết kế gốc (BRD, PRD, kiến trúc Phase 1, đặc tả Phase 2–3). Giữ nguyên, không sửa |
| [archive/](archive/) | Tài liệu quá trình: báo cáo audit/review, nhật ký thực hiện Phase 1–2, đặc tả API đề xuất cho AI Core |

## Trạng thái

Chưa sẵn sàng production. Những việc còn chặn được liệt kê ở [DEPLOYMENT.md](DEPLOYMENT.md#việc-còn-chặn-production)
và [archive/audit/PHASE1_GAP_ANALYSIS.md](archive/audit/PHASE1_GAP_ANALYSIS.md). Lưu ý chính:

- Chưa kiểm thử đầu-cuối với Supabase, LLM thật, OCR scan và Docker trên hạ tầng thật; chưa đánh giá chất lượng/thiên lệch trên tập pilot được phép.
- Che PII là best effort; cần model trong mạng được kiểm soát, chặn egress và phê duyệt trước khi dùng CV thật.
- Semantic retrieval (BGE) và Learning-to-Rank có trong mã nhưng tắt, chờ endpoint thật và dữ liệu HR gán nhãn.
- Service-role key từng xuất hiện trong lịch sử Git **phải được thu hồi/đổi** trước khi dùng project Supabase đó cho dữ liệu thật.
