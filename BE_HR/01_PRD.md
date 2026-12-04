# PRD — VinUni HRApp (hỗ trợ sàng lọc CV)

| Thuộc tính | Giá trị |
|---|---|
| Phiên bản tài liệu | 1.0, ngày 04/12/2026 |
| Mô tả | Yêu cầu sản phẩm **theo những gì hệ thống đã xây dựng** (as-built), nhánh `refactor/handover` |
| Nguồn gốc | Thiết kế ban đầu trong `doc/HRA_BRD.md`, `doc/HRA_PRD.md` (giữ nguyên, không sửa) và đặc tả Phase 2–3 trong `doc/` |
| Trạng thái sản phẩm | Chạy được trên máy và staging; **chưa sẵn sàng production** (xem mục 9) |

---

## 1. Bối cảnh và vấn đề

Bộ phận Nhân sự VinUniversity nhận nhiều CV cho mỗi vị trí (không phải giảng viên), pilot với nhóm vị trí IT. Việc đọc thủ công từng CV:

- tốn thời gian, khó nhất quán giữa các người đọc;
- khó giải thích vì sao một hồ sơ được ưu tiên hay bị loại;
- dễ bỏ sót hồ sơ khó đọc (PDF scan, ảnh);
- khó tuân thủ yêu cầu lưu trữ và xóa dữ liệu ứng viên.

## 2. Mục tiêu sản phẩm

1. Mỗi vị trí có **bộ tiêu chí đã được duyệt**; mọi hồ sơ được xem xét theo cùng bộ tiêu chí đó.
2. Mỗi nhận định về hồ sơ có **bằng chứng trích từ CV** để HR kiểm tra.
3. HR **ưu tiên rà soát** được số lượng lớn CV: biết hồ sơ nào đủ bằng chứng, hồ sơ nào cần xác minh, hồ sơ nào có dấu hiệu không đạt tiêu chí bắt buộc.
4. **AI chỉ gợi ý, con người quyết định.** Hệ thống không tự shortlist, loại hay đổi trạng thái hồ sơ.
5. Dữ liệu ứng viên được truy cập, lưu trữ và xóa theo chính sách, có audit.

### Không phải mục tiêu

- Tự động ra quyết định tuyển dụng hoặc dùng ngưỡng điểm để loại ứng viên.
- So sánh xếp hạng giữa các vị trí khác nhau.
- Tuyển dụng giảng viên; đánh giá "culture fit", tính cách hay đặc điểm cá nhân không liên quan công việc.
- Crawl CV từ nguồn online; SSO (chưa làm).
- Onboarding sau khi nhận việc.

## 3. Người dùng và vai trò

| Vai trò | Mô tả | Việc chính trong hệ thống |
|---|---|---|
| **HR Recruiter** | Người dùng chính, phụ trách vị trí được gán | Tạo vị trí, soạn/duyệt tiêu chí, nhận CV, rà soát xếp hạng, đổi trạng thái hồ sơ, chia sẻ shortlist, đặt lịch phỏng vấn, gửi thư |
| **Hiring Manager (HM)** | Trưởng bộ phận chuyên môn | Duyệt chuyên môn bộ tiêu chí, xem shortlist được chia sẻ, phản hồi, nộp scorecard phỏng vấn |
| **HR Lead** | Quản lý tuyển dụng | Thấy mọi vị trí, giao người phụ trách, duyệt thẳng tiêu chí, xuất bản template rubric, kiểm định chất lượng AI, xác nhận xóa dữ liệu |
| **Admin** | Quản trị hệ thống | Tài khoản và vai trò, phòng ban, cấu hình AI, hộp thư Gmail, audit, sức khỏe worker |
| **Ứng viên** | Người ngoài, không có tài khoản nội bộ | Nộp CV qua cổng `/apply`, đồng ý xử lý dữ liệu, rút đồng ý Talent Pool; tùy chọn đăng nhập Google để theo dõi hồ sơ |

Chi tiết quyền: [06_BAO_MAT_VA_QUYEN_RIENG_TU.md](06_BAO_MAT_VA_QUYEN_RIENG_TU.md#2-phân-quyền).

## 4. Phạm vi chức năng (đã xây dựng)

Mã chức năng F1.x là Phase 1, F2.x là Phase 2, P3-x là Phase 3 theo tài liệu gốc.

### 4.1 Vị trí và JD

| Yêu cầu | Chi tiết |
|---|---|
| Tạo vị trí | Chọn phòng ban; mã vị trí tự sinh theo mẫu phòng ban (ví dụ `REQ-IT-001`); chọn HM khác người tạo và người phụ trách |
| Người phụ trách | Mỗi vị trí có một HR Recruiter phụ trách; Admin/HR Lead đổi được |
| JD có phiên bản | Mỗi lần sửa JD tạo phiên bản mới; JD mới làm tiêu chí cũ không còn hiệu lực |
| Nhập JD từ link | Từ tin tuyển dụng công khai, chỉ tạo bản nháp để HR xem lại |
| Cờ JD | HR Lead yêu cầu người phụ trách sửa JD; người khác sửa JD thì người phụ trách được báo |
| Trạng thái | `OPEN` / `PAUSED` / `CLOSED`, đổi qua lại có lý do và lịch sử |

### 4.2 Tiêu chí đánh giá (rubric)

| Yêu cầu | Chi tiết |
|---|---|
| Nháp do AI | AI đọc JD và đề xuất tiêu chí; hoặc áp template từ thư viện rubric |
| Hai nhóm | **Bắt buộc** / **Ưu tiên**; mặc định 70% / 30%, tổng phải 100%; trọng số trong mỗi nhóm cũng phải 100% |
| Tiêu chí công bằng | Từ chối tiêu chí dựa trên tuổi, giới tính, ngoại hình… |
| Duyệt hai bước | HR duyệt rồi HM duyệt chuyên môn, **hai tài khoản khác nhau**; HM có thể yêu cầu sửa |
| Duyệt thẳng | Admin, HR Lead, hoặc HR phụ trách (tích "tự chịu trách nhiệm") |
| Khóa phiên bản | Tiêu chí đã duyệt không sửa được; muốn đổi thì tạo phiên bản mới |
| Thư viện rubric (F2) | Nhóm nghề, template có phiên bản; HR soạn, HR Lead xuất bản/lưu trữ; tạo template từ bộ tiêu chí đã duyệt |

### 4.3 Nhận CV

| Kênh | Mô tả | Bật bằng |
|---|---|---|
| HR tải lô | PDF, DOCX, JPG, PNG; tối đa 10 MB/file, 50 file và 250 MB/lô | Luôn có |
| Cổng công khai `/apply` (P3-3) | Ứng viên xem vị trí được mở công khai, nộp CV, tích ô đồng ý bắt buộc | `PUBLIC_INTAKE_ENABLED` |
| API cho website ứng viên | Website bên ngoài đẩy CV kèm đồng ý qua `/v1/intake` với khóa riêng | `INTAKE_API_ENABLED` |
| Hộp thư Gmail | Thư có CV đính kèm được nhận, gợi ý vị trí; HR xác nhận gán | `GMAIL_INTAKE_ENABLED` |

Yêu cầu chung: cùng file nộp lại cho cùng vị trí không tạo hồ sơ thứ hai; kênh công khai bắt buộc quét mã độc (ClamAV), giới hạn tần suất, chống bot.

### 4.4 Xử lý CV

- Đọc PDF có text, DOCX; **OCR** cho PDF scan, ảnh JPG/PNG và ảnh trong DOCX (Tesseract).
- CV không đọc được, mờ, quá dài hoặc bị khóa → **"Cần HR kiểm tra"**, không bị loại; HR có nút xử lý lại.
- **Che PII** (tên, email, điện thoại, ngày sinh, địa chỉ…) trước khi lưu text và trước mọi lần gọi model.
- Trích profile: kinh nghiệm, học vấn, kỹ năng, chứng chỉ, ngoại ngữ. HR sửa được thông tin trích sai.
- Cảnh báo trùng lặp trong cùng vị trí và giữa các vị trí; HR quyết định xử lý.

### 4.5 Đánh giá và xếp hạng (JD–CV matching)

JD–CV matching (đánh giá CV theo từng tiêu chí, tính điểm, xếp hạng) do bên **AI Core** phụ trách; tài liệu này chỉ ghi các endpoint HRApp dùng.

| Endpoint | Dùng để làm gì |
|---|---|
| `POST /v1/assessments/run/{position_id}` | Chạy đánh giá các hồ sơ của vị trí theo bộ tiêu chí đã duyệt, rồi làm mới xếp hạng (chạy nền) |
| `POST /v1/assessments/ranking/generate/{position_id}` | Tạo lại snapshot xếp hạng cho vị trí |
| `GET /v1/assessments/ranking/latest/{position_id}` | Lấy bảng xếp hạng mới nhất của vị trí |
| `GET /v1/assessments/{assessment_id}` | Xem kết quả đánh giá một hồ sơ (từng tiêu chí, kèm trích dẫn) |
| `POST /v1/assessments/results/{result_id}/signoff` | HR xác nhận / phản bác kết quả một tiêu chí |
| `GET /v1/assessments/applications/{application_id}/signoffs` | Xem các xác nhận của HR cho một hồ sơ |

Yêu cầu phía HRApp: kết quả AI chỉ là gợi ý; HR xác nhận hoặc phản bác từng kết quả, quyết định ngược với gợi ý cần lý do (override); HR so sánh nhiều ứng viên cạnh nhau trên cùng vị trí.

### 4.6 Quy trình tuyển dụng sau sàng lọc

| Chức năng | Chi tiết |
|---|---|
| Trạng thái hồ sơ | Mới → Đang xem → Shortlist → Phỏng vấn → Đề nghị → Nhận việc; loại ở vòng sàng lọc hoặc vòng phỏng vấn (cần lý do) |
| Shortlist cho HM | HR chia sẻ, chọn cho xem CV hay chỉ tóm tắt; HM phản hồi; HR thu hồi được |
| Phỏng vấn (F2) | Đặt lịch nhiều vòng, người phỏng vấn, phiếu câu hỏi, file `.ics` |
| Scorecard | HM chấm theo tiêu chí, khuyến nghị tổng; HR mở lại được |
| Thư ứng viên | Mẫu thư (mời phỏng vấn, từ chối…); HR xem lại trước khi gửi; mặc định chỉ lưu, không gửi thật |

### 4.7 Talent Pool (P3-1, P3-2)

- Hồ sơ có đồng ý Talent Pool còn hạn được dùng lại cho vị trí khác.
- HR quét pool cho một vị trí (chỉ rule, không gọi LLM), mời ứng viên phù hợp.
- Ứng viên rút đồng ý bằng mã một lần tại `/apply/withdraw`; rút đồng ý chặn dùng lại, không xóa hồ sơ gốc.
- **Không gửi email xin đồng ý**: đồng ý thu ngay lúc nộp hồ sơ.

### 4.8 Báo cáo và chất lượng AI

- Dashboard theo vai trò và hàng việc cần làm (work queue).
- Báo cáo vận hành (phễu tuyển dụng, thời gian xử lý) và báo cáo chất lượng AI (tỷ lệ override, độ phủ…).
- Kiểm định chất lượng: HR Lead lấy mẫu assessment, gắn cờ lỗi, kết luận.

### 4.9 Quản trị và quyền riêng tư

- Đăng nhập email + mật khẩu (Supabase Auth hoặc chế độ local); mật khẩu tạm phải đổi; quên mật khẩu qua email hoặc yêu cầu Admin duyệt.
- Phân quyền theo vai trò và theo vị trí được gán.
- Cấu hình AI (nhà cung cấp, model, endpoint) do Admin chọn trong danh sách được phép; khóa API mã hóa.
- Audit log có chuỗi băm để phát hiện sửa đổi.
- **Retention**: đến hạn theo chính sách đã duyệt, HR tạo case xóa từng hồ sơ; xác nhận bằng OTP; không có job tự xóa hàng loạt.
- Giao diện tiếng Việt (mặc định) và tiếng Anh.

## 5. Luồng người dùng chính

```mermaid
flowchart LR
  A[HR tạo vị trí + JD] --> B[AI đề xuất tiêu chí]
  B --> C[HR duyệt] --> D[HM duyệt]
  D --> E[Nhận CV: tải lô / apply / API / Gmail]
  E --> F[Worker: đọc, OCR, che PII, profile]
  F --> G[Đánh giá + xếp hạng có bằng chứng]
  G --> H[HR rà soát, đổi trạng thái]
  H --> I[Shortlist cho HM]
  I --> J[Phỏng vấn + scorecard]
  J --> K[Đề nghị / nhận việc]
  K --> L[Đóng vị trí]
  L --> M[Retention: xác nhận xóa]
```

Chi tiết từng bước và trạng thái: [03_THIET_KE_KY_THUAT.md](03_THIET_KE_KY_THUAT.md#2-luồng-nghiệp-vụ-và-trạng-thái).

## 6. Yêu cầu phi chức năng

| Nhóm | Yêu cầu |
|---|---|
| Riêng tư | PII bị che trước khi tới model; danh tính trích cục bộ; endpoint AI mặc định chỉ trong mạng nội bộ (`ALLOW_EXTERNAL_API=false`) |
| An toàn đầu vào | Quét mã độc, giới hạn kích thước/số trang/điểm ảnh, rate limit theo IP băm, honeypot |
| Toàn vẹn | Audit chuỗi băm; worker có khóa và fencing để không ghi đè kết quả |
| Khả dụng | Một process API + PostgreSQL; worker khôi phục job khi process cũ chết |
| Ngôn ngữ | Giao diện Việt/Anh; MVP xử lý CV và JD tiếng Anh (OCR có thể thêm gói tiếng Việt) |
| Hiệu năng | Các mốc 30 giây–2 phút cho danh sách, 2–5 phút/hồ sơ cho rà soát chi tiết là ước lượng, chưa phải SLA |

## 7. Chỉ số thành công

| Chỉ số | Cách dùng |
|---|---|
| Thời gian HR rà soát một hồ sơ | Đo baseline trong pilot, đặt mục tiêu sau |
| Chất lượng JD–CV matching | Do AI Core đo và báo cáo |
| Tỷ lệ override | Theo dõi ở báo cáo chất lượng AI |
| Số hồ sơ cần HR kiểm tra | Đo chất lượng đầu vào |
| Sự cố dữ liệu | Mục tiêu không có sự cố nghiêm trọng trong pilot |

## 8. Giả định và ràng buộc

- Tuân thủ pháp luật về dữ liệu cá nhân và chính sách VinUni; câu chữ thông báo đồng ý cần Pháp chế duyệt.
- Thời hạn lưu trữ theo bản chính sách đã duyệt trong DB (hiện: 12 tháng sau khi đóng vị trí, hoặc tới 5 năm khi có đồng ý Talent Pool còn hiệu lực); cần Pháp chế xác nhận.
- Model AI ưu tiên chạy nội bộ; dịch vụ ngoài chỉ dùng với dữ liệu tổng hợp cho tới khi được phê duyệt.
- Không dùng CV thật trên môi trường chưa được phê duyệt.

## 9. Trạng thái và việc còn lại trước production

| Việc | Ghi chú |
|---|---|
| Kiểm thử đầu-cuối trên hạ tầng thật | Supabase, LLM thật, OCR scan, Docker |
| Đánh giá chất lượng và thiên lệch | Trên tập pilot được phép, có nhãn HR |
| Egress/DLP, DR, giám sát | Giám sát worker từ bên ngoài process |
| Bảo vệ phiên | Token đang lưu trong `localStorage` |
| Khóa Supabase cũ | Service-role key từng nằm trong lịch sử Git phải được thu hồi/đổi |
| CAPTCHA cổng công khai | Chưa có; hiện chỉ rate limit và honeypot |
| Website ứng viên riêng | Sẽ thu CV và đồng ý, đẩy vào HRA qua API; `/apply` là bản thay thế tạm |
