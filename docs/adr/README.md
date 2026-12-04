# Quyết định kiến trúc (ADR)

Mỗi file ghi một quyết định quan trọng: bối cảnh, quyết định, hệ quả. Rút từ `archive/audit/`, `doc/` và mã hiện tại.
Muốn thay đổi một quyết định thì viết ADR mới thay thế ADR cũ (ghi "Thay thế bởi …" ở ADR cũ), không xóa ADR cũ.

| Số | Quyết định | Trạng thái |
|---|---|---|
| [0001](0001-deterministic-matching-first.md) | Matching: rule tất định trước, LLM chỉ bổ sung, điểm do code tính; LTR có cổng | Đang áp dụng |
| [0002](0002-redact-candidate-identity-before-model.md) | Che danh tính ứng viên trước khi gửi model | Đang áp dụng |
| [0003](0003-consent-at-submission-no-consent-emails.md) | Thu đồng ý khi nộp hồ sơ, không gửi email xin đồng ý | Đang áp dụng |
| [0004](0004-ai-advises-humans-decide.md) | AI chỉ gợi ý, con người quyết định | Đang áp dụng |
| [0005](0005-in-process-worker-postgres-queue.md) | Worker chạy trong process API, hàng đợi là bảng PostgreSQL | Đang áp dụng |

Mẫu cho ADR mới:

```markdown
# NNNN. Tiêu đề ngắn

- Trạng thái: Đề xuất | Đang áp dụng | Thay thế bởi NNNN
- Ngày: YYYY-MM-DD

## Bối cảnh
## Quyết định
## Hệ quả
## Tham khảo
```
