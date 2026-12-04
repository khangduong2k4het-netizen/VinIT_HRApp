# 0001. Matching: rule tất định trước, LLM chỉ bổ sung; LTR có cổng

- Trạng thái: Đang áp dụng

## Bối cảnh

HR cần so CV với tiêu chí của vị trí. Nếu để LLM chấm điểm trực tiếp:

- cùng CV chạy hai lần có thể ra hai kết quả khác nhau;
- không giải thích được vì sao điểm như vậy;
- mỗi lần chạy lại đều tốn phí gọi model;
- model có thể "kết luận" không đạt chỉ vì không tìm thấy bằng chứng.

## Quyết định

1. **Rule tất định chạy trước** cho các tiêu chí đo được: kỹ năng, số năm kinh nghiệm, bằng cấp, chứng chỉ, ngoại ngữ
   (`services/matching/deterministic_matching.py`).
2. **LLM chỉ xử lý tiêu chí rule chưa quyết định được**, và chỉ nhận các đoạn CV liên quan tới tiêu chí đó.
3. **Code tính điểm, cổng tiêu chí bắt buộc, độ phủ bằng chứng và thứ hạng**, không phải LLM. Mọi trích dẫn phải khớp văn bản CV và số trang.
4. **Thiếu bằng chứng là `UNCLEAR`** (cần HR xác minh), không phải "không đạt", trừ khi CV có dữ kiện mâu thuẫn rõ (ví dụ số năm thấp hơn yêu cầu).
5. **Fingerprint**: mỗi assessment gắn với CV, profile, tiêu chí, cấu hình AI và các version prompt/rule/policy. Cùng fingerprint thì dùng lại kết quả,
   không gọi model. Đổi hành vi thì phải tăng version (`core/config.py`), để kết quả cũ không bị trộn với hành vi mới.
6. **Semantic retrieval (pgvector + BGE) và Learning-to-Rank tắt mặc định.** Semantic chỉ bổ sung đoạn CV ứng viên cho LLM fallback.
   LTR ở `SHADOW` chỉ ghi điểm; ở `ACTIVE` chỉ đổi thứ tự **trong cùng nhóm** trạng thái tiêu chí bắt buộc và độ phủ, và chỉ với model
   đã qua cổng holdout (NDCG@10, pairwise accuracy, số ví dụ) và được phê duyệt.

## Hệ quả

- Kết quả lặp lại được và giải thích được bằng bằng chứng cụ thể; chạy lại không tốn phí model khi đầu vào không đổi.
- Rule phải được bảo trì cẩn thận: audit từng phát hiện rule tạo `MATCH`/`NO_MATCH` sai (số năm, ngoại ngữ, bằng cấp, cụm từ kỹ năng);
  mỗi sửa đổi rule cần test hồi quy và tăng `DETERMINISTIC_RULES_VERSION`.
- Chưa bật LTR `ACTIVE` khi chưa có bộ dữ liệu HR gán nhãn đủ lớn; dữ liệu xuất hiện tại chỉ là nhãn yếu từ trạng thái vận hành.

## Tham khảo

- `doc/MATCHING_STABILITY.md` (nguyên tắc, công thức, cách đo ổn định)
- `archive/audit/MATCHING_PHASE0_2_AUDIT.md`, `archive/audit/MATCHING_PHASE0_2_FIXES.md`
- `archive/audit/PGVECTOR_BGE_LTR_IMPLEMENTATION.md`
- Mã: `workers/processing/assessment.py`, `workers/processing/ranking.py`, `services/matching/`
