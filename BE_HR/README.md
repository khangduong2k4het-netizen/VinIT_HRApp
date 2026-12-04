# Bộ tài liệu VinUni HRApp

Bộ tài liệu sản phẩm và kỹ thuật của **VinUni HRApp**: ứng dụng hỗ trợ bộ phận Nhân sự VinUniversity sàng lọc CV theo tiêu chí đã duyệt,
có bằng chứng, với nguyên tắc **AI chỉ gợi ý, con người quyết định**.

- Ngày lập: 04/12/2026
- Phạm vi: mã trên nhánh `main`
- Ngôn ngữ: tiếng Việt; tên bảng, biến, endpoint giữ nguyên tiếng Anh như trong mã

## Mục lục

| # | Tài liệu | Dành cho | Nội dung |
|---|---|---|---|
| 1 | [PRD — Yêu cầu sản phẩm](01_PRD.md) | Mọi người | Bối cảnh, mục tiêu, vai trò, phạm vi chức năng, yêu cầu phi chức năng, chỉ số, việc còn lại |
| 2 | [Kiến trúc hệ thống](02_KIEN_TRUC.md) | Kỹ sư, vận hành | Thành phần, sơ đồ ngữ cảnh / thành phần / triển khai, worker, xác thực, quyết định kiến trúc |
| 3 | [Thiết kế kỹ thuật](03_THIET_KE_KY_THUAT.md) | Kỹ sư | Máy trạng thái, nhận và xử lý CV, che PII, cấu hình AI, Talent Pool, retention, audit, frontend |
| 4 | [Mô hình dữ liệu](04_MO_HINH_DU_LIEU.md) | Kỹ sư, DBA | Quy ước, sơ đồ quan hệ, vòng đời dữ liệu, 77 bảng theo nhóm, storage, migration |
| 5 | [Tài liệu API](05_API.md) | Kỹ sư, đối tác tích hợp | Quy ước, lỗi, luồng gọi, 209 endpoint theo nhóm |
| 6 | [Bảo mật và quyền riêng tư](06_BAO_MAT_VA_QUYEN_RIENG_TU.md) | Bảo mật, Pháp chế, kỹ sư | Xác thực, phân quyền, dữ liệu cá nhân, đồng ý, bảo vệ đầu vào, bí mật, audit, khoảng trống |
| 7 | [Triển khai và vận hành](07_TRIEN_KHAI_VAN_HANH.md) | Vận hành | Môi trường, chạy trên máy, Docker + nginx, cập nhật, giám sát, sự cố, đổi bí mật, việc định kỳ |
| 8 | [Kiểm thử và chất lượng](08_KIEM_THU_VA_CHAT_LUONG.md) | Kỹ sư, QA | Lớp test, cách chạy, CI, đánh giá chất lượng AI, tiêu chí hoàn thành |

## Đọc theo vai trò

- **Người mới vào dự án**: 1 → 2 → 3, rồi chạy thử theo mục 2 của tài liệu 7.
- **Quản lý sản phẩm / HR**: 1, mục 2 của 3 (luồng và trạng thái), 6.
- **Bảo mật / Pháp chế**: 6, mục 8–9 của 3 (đồng ý, retention), mục 9 của 1.
- **Vận hành**: 7, 2, 6.

## Tài liệu liên quan trong repo

| Vị trí | Nội dung |
|---|---|
| `docs/` | Tài liệu bàn giao cho nhà phát triển: `CONFIG.md` (toàn bộ biến môi trường, sinh tự động), `PERMISSIONS.md` (bảng quyền đầy đủ), `RUNBOOK.md`, `CONTRIBUTING.md`, `adr/` |
| `doc/` | Tài liệu thiết kế gốc: BRD, PRD, thiết kế CSDL, giao diện, đặc tả Phase 2–3. **Giữ nguyên, không sửa** |
| `archive/` | Báo cáo audit và nhật ký thực hiện các phase trước |
| `LOCAL_DEV.md`, `DEPLOYMENT.md` | Chạy trên máy; triển khai, migration, giám sát worker |

Phần JD–CV matching do bên AI Core phụ trách; bộ tài liệu này chỉ ghi các endpoint liên quan.

Khi mã thay đổi, ưu tiên cập nhật `docs/` (có kiểm tra tự động); bộ tài liệu này là ảnh chụp tại ngày lập.
