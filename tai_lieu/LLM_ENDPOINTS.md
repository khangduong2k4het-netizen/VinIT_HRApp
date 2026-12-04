# Endpoint LLM trong HRApp

HRApp dùng LLM ở đâu và để làm gì. Phần đối chiếu JD–CV do bên AI Core làm; tài liệu này chỉ liệt kê các endpoint và mục đích.

## 1. Endpoint LLM mà HRApp gọi ra ngoài

| Endpoint | Dùng để làm gì | Bắt buộc |
|---|---|---|
| `POST {LLM_API_BASE}/chat/completions` | Mọi tác vụ AI (bảng mục 2). Chuẩn OpenAI-compatible, trả JSON | Có (trừ khi dùng AI giả lập `LLM_PROVIDER=mock` để dev) |
| `POST {EMBEDDING_API_BASE}/embeddings` | Tạo vector cho các đoạn CV để chọn đúng đoạn liên quan trước khi gửi đi đối chiếu (semantic retrieval, model BGE) | Không, tắt mặc định |

Cấu hình: `LLM_API_BASE`, `LLM_API_KEY`, `LLM_MODEL_NAME` (hoặc Admin chọn ở trang **Quản trị AI**); `EMBEDDING_*` cho embedding.
Mặc định chỉ cho phép endpoint trong mạng nội bộ (`ALLOW_EXTERNAL_API=false`).

## 2. Các tác vụ dùng `/chat/completions`

| Tác vụ | Dùng để làm gì | Khi nào được gọi | Gửi đi | Nhận về |
|---|---|---|---|---|
| Kiểm tra kết nối | Xác nhận endpoint, model, API key dùng được | Admin bấm **Test kết nối** | Câu "Reply OK", không có dữ liệu ứng viên | Phản hồi bất kỳ |
| Nhập JD từ link | Biến trang tin tuyển dụng thành bản nháp JD cho HR xem lại | HR dán link khi tạo vị trí | Text trang tuyển dụng | Tên vị trí, cấp bậc, nội dung JD, ghi chú |
| Đề xuất tiêu chí (AIC-01) | Gợi ý bộ tiêu chí Bắt buộc / Ưu tiên từ JD | HR bấm tạo tiêu chí bằng AI | Tên vị trí + JD | Danh sách tiêu chí, trọng số, từ khóa bằng chứng |
| Trích profile (AIC-02) | Đọc CV thành profile có cấu trúc: kinh nghiệm, học vấn, kỹ năng, chứng chỉ, ngoại ngữ | Worker, mỗi CV sau khi đọc file | Text CV đã che thông tin cá nhân | Profile có số trang nguồn |
| Đối chiếu tiêu chí (AIC-03, **JD–CV matching**) | Đánh giá CV theo từng tiêu chí, kèm trích dẫn bằng chứng | Worker, khi đánh giá hồ sơ; chỉ cho tiêu chí mà rule của HRApp chưa tự quyết được | Tiêu chí + profile + các đoạn CV liên quan | Mỗi tiêu chí: Đáp ứng tốt / Đáp ứng / Chưa rõ / Chưa đáp ứng, kèm trích dẫn |

Ghi chú:

- Kết quả AI chỉ là **gợi ý**: tiêu chí phải được HR và Hiring Manager duyệt; mọi quyết định về ứng viên do người thực hiện.
- Điểm và thứ hạng do HRApp tự tính từ kết quả đối chiếu, không lấy điểm do model đưa ra.
- Text gửi đi đã được che tên, email, điện thoại, ngày sinh, địa chỉ; tên và liên hệ của ứng viên không bao giờ được gửi.

## 3. Endpoint của HRApp có dùng LLM

Các API của HRApp mà khi gọi sẽ kéo theo lời gọi LLM:

| Endpoint HRApp | Ai gọi | Tác vụ LLM |
|---|---|---|
| `POST /v1/admin/ai/test-connection` | Admin | Kiểm tra kết nối |
| `POST /v1/positions/jd-import` | HR | Nhập JD từ link |
| `POST /v1/criteria/generate/{position_id}` | HR | Đề xuất tiêu chí |
| `POST /v1/applications/upload-batch/{position_id}` (và các kênh nhận CV khác: `/apply`, `/v1/intake`, Gmail) | HR / ứng viên / website đối tác | Trích profile, rồi đối chiếu tiêu chí nếu vị trí đã có tiêu chí được duyệt (chạy nền trong worker) |
| `POST /v1/applications/{application_id}/reprocess` | HR | Xử lý lại một CV: trích profile rồi đối chiếu tiêu chí (chạy nền) |
| `POST /v1/assessments/run/{position_id}` | HR | Đối chiếu tiêu chí cho các hồ sơ của vị trí (chạy nền) |

Các endpoint quản lý cấu hình AI (chỉ Admin, không gọi LLM): `GET /v1/admin/ai/config`, `POST /v1/admin/ai/config`,
`POST /v1/admin/ai/config/{config_id}/enable`, `GET /v1/admin/ai/active-config`, `GET /v1/admin/ai/options`.

## 4. Không dùng LLM

Quét Talent Pool cho vị trí, xếp hạng, che thông tin cá nhân, trích tên/liên hệ ứng viên và các rule đối chiếu kỹ năng, số năm, bằng cấp, chứng chỉ,
ngoại ngữ đều chạy trong HRApp, không gọi LLM.
