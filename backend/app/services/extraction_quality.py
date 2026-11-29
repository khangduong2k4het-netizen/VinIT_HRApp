"""CV có đọc được chữ không — trước khi kết luận ứng viên thiếu kỹ năng.

Vấn đề thật
-----------
Khi trích xuất văn bản hỏng (PDF scan không OCR được, PDF chỉ có ảnh, tệp bị
mã hoá một phần), `cv_text` gần như rỗng. Bộ chấm khi đó không tìm thấy bằng
chứng cho **bất kỳ** tiêu chí nào và trả `UNCLEAR` cho tất cả. Giao diện hiện
"Cần HR xác minh" cho từng tiêu chí, nên HR nhận một danh sách 7/7 việc phải
làm — trong khi sự thật là máy không đọc được CV và việc cần làm là **xin lại
bản CV có lớp văn bản**.

Hai tình huống đó phải khác tên, vì việc phải làm khác nhau hoàn toàn:
    * "ứng viên không nêu Docker"  → HR đọc và quyết định.
    * "máy không đọc được CV"      → HR không cần đọc gì cả; cần lấy CV khác.

Ngưỡng ở đây cố tình **rất thấp**. Mục tiêu không phải đánh giá CV hay/dở mà
chỉ bắt trường hợp văn bản rỗng hoặc vô nghĩa. Một CV ngắn, sơ sài, tiếng Việt
không dấu vẫn phải đi tiếp bình thường — đoán sai theo hướng "hỏng" sẽ chặn
đúng những CV thật mà hệ thống cần chấm.

Không đọc DB, không gọi dịch vụ ngoài: hàm thuần, test được.
"""
from __future__ import annotations

import re
from typing import Any, Dict

#: Dưới ngưỡng này thì không thể rút ra bằng chứng nào đáng tin.
#:
#: 30 ký tự là một câu ngắn ("Nguyen Van A. Fresher Python."). Cố ý đặt thấp:
#: mục tiêu của bộ kiểm này là bắt văn bản RỖNG hoặc rác, không phải đánh giá
#: CV viết dài hay ngắn. Đoán sai theo hướng "hỏng" sẽ chặn đúng những CV thật
#: mà hệ thống cần chấm — và người dùng chỉ thấy "CV không đọc được" cho một tệp
#: hoàn toàn đọc được, nên họ không biết phải làm gì.
#:
#: Các trường hợp hỏng thật đều đã bị bắt bởi EMPTY hoặc NO_ALPHABETIC trước khi
#: tới ngưỡng này: OCR rỗng trả chuỗi trống, PDF chỉ có ảnh trả vài ký tự điều
#: khiển, tệp mã hoá hỏng trả ký tự thay thế U+FFFD.
MIN_MEANINGFUL_CHARS = 30

#: Tỉ lệ ký tự "có nghĩa" (chữ, số) trên tổng độ dài. Văn bản trích từ PDF hỏng
#: thường đầy ký tự điều khiển, dấu thay thế (U+FFFD) và ký tự lạ.
MIN_ALNUM_RATIO = 0.35

#: Tiêu đề trang do chính bộ trích xuất chèn vào. Không tính là nội dung.
_PAGE_MARKER = re.compile(r"---\s*Page\s*\d+\s*---", re.IGNORECASE)


def _meaningful_text(text: str) -> str:
    return _PAGE_MARKER.sub(" ", text or "")


def assess_extraction_quality(cv_text: str) -> Dict[str, Any]:
    """Trả ``{'usable': bool, 'reason': str, 'stats': {...}}``.

    ``usable=False`` nghĩa là **không nên chấm**: chấm tiếp sẽ tạo ra một loạt
    kết luận "thiếu bằng chứng" không có thật, rồi đẩy hết sang HR.

    Các `reason`:
        EMPTY            – không có ký tự nào.
        TOO_SHORT        – quá ít chữ để tìm bằng chứng.
        LOW_TEXT_RATIO   – phần lớn là ký tự rác/điều khiển.
        NO_ALPHABETIC    – không có chữ cái nào (chỉ số, ký hiệu).
    """
    raw = cv_text or ""
    text = _meaningful_text(raw)
    stripped = text.strip()
    alnum = sum(1 for char in stripped if char.isalnum())
    alphabetic = sum(1 for char in stripped if char.isalpha())
    ratio = (alnum / len(stripped)) if stripped else 0.0
    # Số "từ" chỉ để chẩn đoán hiển thị cho HR; không dùng để quyết định.
    words = len([w for w in re.split(r"\s+", stripped) if w])

    stats = {
        "chars": len(stripped),
        "words": words,
        "alnum_chars": alnum,
        "alnum_ratio": round(ratio, 3),
    }

    if not stripped:
        return {"usable": False, "reason": "EMPTY", "stats": stats}
    if alphabetic == 0:
        # Toàn số/ký hiệu: không thể là CV, và không thể trích dẫn nguyên văn.
        return {"usable": False, "reason": "NO_ALPHABETIC", "stats": stats}
    if alnum < MIN_MEANINGFUL_CHARS:
        return {"usable": False, "reason": "TOO_SHORT", "stats": stats}
    if ratio < MIN_ALNUM_RATIO:
        return {"usable": False, "reason": "LOW_TEXT_RATIO", "stats": stats}
    return {"usable": True, "reason": "OK", "stats": stats}


#: Câu giải thích cho HR, theo từng lý do. Viết ở đây (không phải ở giao diện)
#: để lớp API và giao diện không nói hai phiên bản khác nhau của cùng một sự thật.
EXTRACTION_REASON_TEXT = {
    "EMPTY": "CV không có nội dung văn bản nào — nhiều khả năng là bản scan hoặc ảnh.",
    "NO_ALPHABETIC": "CV không đọc ra được chữ nào.",
    "TOO_SHORT": "CV đọc ra quá ít chữ để đối chiếu tiêu chí.",
    "LOW_TEXT_RATIO": "Phần lớn nội dung CV không đọc được thành chữ.",
}


def extraction_reason_message(reason: str) -> str:
    """Câu cho người dùng; lý do lạ không được làm vỡ giao diện."""
    return EXTRACTION_REASON_TEXT.get(
        reason,
        "CV không đọc được nội dung văn bản.",
    )
