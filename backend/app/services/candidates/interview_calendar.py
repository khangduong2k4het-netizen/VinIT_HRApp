"""Interview calendar (.ics) builder and AI evidence-grounded prep brief synthesizer.

Both helpers are pure / deterministic:
- ``build_ics`` produces an RFC 5545 UTF-8 iCalendar payload ready for Outlook / Google Calendar.
  Candidate contact PII and CV text are never placed in the .ics file.
- ``build_prep_brief`` turns existing criterion assessment results into structured interview
  talking points (what to probe for UNCLEAR / needs_verification / NO_MATCH criteria, plus
  verified strengths) with zero extra LLM calls.
"""

from __future__ import annotations

import re
import zlib
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

VN_TZ = timezone(timedelta(hours=7))

FORMAT_LABELS = {
    "ONLINE": "Trực tuyến (Online)",
    "ONSITE": "Trực tiếp tại VinUni",
    "PHONE": "Điện thoại",
}


def _to_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def format_vn_slot(starts_at: datetime, ends_at: datetime) -> str:
    """Human-readable Vietnam time slot used to prefill F3.05 {thoi_gian_pv}."""
    s = _to_utc(starts_at).astimezone(VN_TZ)
    e = _to_utc(ends_at).astimezone(VN_TZ)
    if s.date() == e.date():
        return f"{s.strftime('%H:%M')} - {e.strftime('%H:%M')}, {s.strftime('%d/%m/%Y')} (GMT+7)"
    return f"{s.strftime('%H:%M %d/%m/%Y')} - {e.strftime('%H:%M %d/%m/%Y')} (GMT+7)"


def _ics_escape(value: str) -> str:
    cleaned = value.replace("\r\n", "\n").replace("\r", "\n")
    return cleaned.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _fold_line(line: str) -> str:
    """RFC 5545 line folding (<= 75 octets per line)."""
    raw = line.encode("utf-8")
    if len(raw) <= 75:
        return line
    parts: list[str] = []
    buf = bytearray()
    limit = 75
    for ch in line:
        enc = ch.encode("utf-8")
        if len(buf) + len(enc) > limit:
            parts.append(buf.decode("utf-8"))
            buf = bytearray(b" " + enc)
            limit = 75
        else:
            buf.extend(enc)
    if buf:
        parts.append(buf.decode("utf-8"))
    return "\r\n".join(parts)


def safe_ics_filename(position_code: str | None, round_no: int) -> str:
    code = re.sub(r"[^A-Za-z0-9_-]", "", (position_code or "HRA").upper())[:32] or "HRA"
    return f"interview-{code}-round-{int(round_no)}.ics"


def build_ics(
    *,
    session_id: str,
    position_code: str | None,
    position_title: str,
    round_no: int,
    title: str,
    starts_at: datetime,
    ends_at: datetime,
    fmt: str,
    location_or_link: str | None,
    prep_notes: str | None = None,
) -> bytes:
    start_utc = _to_utc(starts_at)
    end_utc = _to_utc(ends_at)
    now_utc = datetime.now(timezone.utc)
    code_prefix = f"[{position_code}] " if position_code else ""
    summary = f"{code_prefix}{title} (Vòng {round_no}) - {position_title}"
    location = (location_or_link or "").strip() or (
        "Trường Đại học VinUni" if fmt == "ONSITE" else FORMAT_LABELS.get(fmt, fmt)
    )
    desc_lines = [
        f"Vị trí: {position_title}" + (f" ({position_code})" if position_code else ""),
        f"Vòng phỏng vấn: {round_no}",
        f"Hình thức: {FORMAT_LABELS.get(fmt, fmt)}",
    ]
    if location_or_link:
        desc_lines.append(f"Địa điểm / Link: {location_or_link.strip()}")
    if prep_notes and prep_notes.strip():
        desc_lines.append(f"Ghi chú chuẩn bị: {prep_notes.strip()}")
    desc_lines.append("Tạo từ VinUni HRA — mở hồ sơ ứng viên trong hệ thống để xem bằng chứng CV và gợi ý câu hỏi.")

    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//VinUniversity//HRA Interview Coordination//VI",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "BEGIN:VEVENT",
        f"UID:hra-interview-{session_id}@vinuni.edu.vn",
        f"DTSTAMP:{now_utc.strftime('%Y%m%dT%H%M%SZ')}",
        f"DTSTART:{start_utc.strftime('%Y%m%dT%H%M%SZ')}",
        f"DTEND:{end_utc.strftime('%Y%m%dT%H%M%SZ')}",
        f"SUMMARY:{_ics_escape(summary)}",
        f"LOCATION:{_ics_escape(location)}",
        f"DESCRIPTION:{_ics_escape(chr(10).join(desc_lines))}",
        "STATUS:CONFIRMED",
        "END:VEVENT",
        "END:VCALENDAR",
    ]
    return ("\r\n".join(_fold_line(line) for line in lines) + "\r\n").encode("utf-8")


_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"(?<!\d)(?:\+?\d[\s.\-()]?){8,}(?!\d)")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
_URL_RE = re.compile(r"https?://\S+|www\.\S+")

_GROUP_KEYWORDS = (
    (
        "DEGREE",
        (
            "bằng",
            "degree",
            "bachelor",
            "master",
            "phd",
            "education",
            "cử nhân",
            "thạc sĩ",
            "tiến sĩ",
            "chứng chỉ",
            "certificat",
            "diploma",
        ),
    ),
    (
        "SOFT",
        (
            "communicat",
            "giao tiếp",
            "teamwork",
            "collaborat",
            "leadership",
            "mentor",
            "problem-solving",
            "problem solving",
            "kỹ năng mềm",
            "stakeholder",
            "present",
        ),
    ),
    (
        "TECH",
        (
            "python",
            "java",
            "sql",
            "framework",
            "api",
            "backend",
            "frontend",
            "machine learning",
            "data structure",
            "docker",
            "kubernetes",
            "cloud",
            "algorithm",
            "testable",
            "clean",
            "deployment",
            "fastapi",
            "tech",
            "kỹ thuật",
            "lập trình",
        ),
    ),
    ("EXPERIENCE", ("experience", "kinh nghiệm", "years", "năm", "project", "dự án", "engineering", "development")),
)

# Criterion names come straight from the JD (usually English and often cut mid-sentence), so they are never
# pasted into a question. Known topics have hand-written, conversational Vietnamese questions; everything else
# falls back to the generic per-group templates below, which only use a short Vietnamese topic phrase.
# Entry: keyword -> (topic phrase, question when the CV is silent, probing question, what to listen for)
_TOPICS = (
    (
        "fastapi",
        "FastAPI và các framework backend",
        "Bạn đã từng làm việc với framework backend như FastAPI chưa? Nếu rồi, bạn kể mình nghe bạn dùng nó vào việc gì nhé.",
        "Khi dựng một API bằng FastAPI hoặc framework tương tự, bạn thường tổ chức code, xử lý lỗi và kiểm thử như thế nào?",
        "Biết cách chia tầng, kiểm tra dữ liệu đầu vào, xử lý lỗi và viết test; giải thích được vì sao chọn framework đó.",
    ),
    (
        "framework",
        "các framework backend",
        "Bạn đã từng làm việc với framework backend nào chưa? Bạn kể mình nghe bạn dùng nó vào việc gì nhé.",
        "Khi dựng một API bằng framework backend, bạn thường tổ chức code, xử lý lỗi và kiểm thử như thế nào?",
        "Biết cách chia tầng, kiểm tra dữ liệu đầu vào, xử lý lỗi và viết test; giải thích được vì sao chọn framework đó.",
    ),
    (
        "python",
        "Python",
        "CV chưa nói rõ mức độ dùng Python của bạn. Bạn dùng Python vào những việc gì, và ở mức nào?",
        "Bạn kể giúp mình về một dự án Python bạn tâm đắc nhất: bạn thiết kế thế nào, dùng thư viện nào và vì sao?",
        "Biết tổ chức code, chọn thư viện phù hợp, có kiểm thử và nói được các đánh đổi khi thiết kế.",
    ),
    (
        "machine learning",
        "machine learning và cấu trúc dữ liệu",
        "CV chưa thể hiện rõ nền tảng machine learning và cấu trúc dữ liệu. Bạn đã áp dụng chúng vào việc gì, kể mình nghe một ví dụ nhé?",
        "Gần đây bạn chọn thuật toán hoặc cấu trúc dữ liệu cho một bài toán như thế nào, và vì sao lại chọn cách đó?",
        "Giải thích được lý do chọn, các đánh đổi (độ phức tạp, độ chính xác) và cách đánh giá kết quả.",
    ),
    (
        "data structure",
        "machine learning và cấu trúc dữ liệu",
        "CV chưa thể hiện rõ nền tảng về cấu trúc dữ liệu. Bạn đã áp dụng chúng vào việc gì, kể mình nghe một ví dụ nhé?",
        "Gần đây bạn chọn cấu trúc dữ liệu cho một bài toán như thế nào, và vì sao lại chọn cách đó?",
        "Giải thích được lý do chọn, các đánh đổi (độ phức tạp, bộ nhớ) và cách kiểm chứng.",
    ),
    (
        "clean",
        "việc viết code sạch, dễ kiểm thử",
        "Bạn thường làm gì để code của mình dễ đọc, dễ kiểm thử và dễ bảo trì? Cho mình một ví dụ cụ thể nhé.",
        "Bạn kể giúp mình một lần bạn phải cải tạo hoặc viết test cho đoạn code khó bảo trì: bạn đã làm thế nào?",
        "Có thói quen cụ thể (đặt tên, tách hàm, viết test, tài liệu, review) và minh họa được bằng một ví dụ thật.",
    ),
    (
        "testable",
        "việc viết code sạch, dễ kiểm thử",
        "Bạn thường làm gì để code của mình dễ đọc, dễ kiểm thử và dễ bảo trì? Cho mình một ví dụ cụ thể nhé.",
        "Bạn kể giúp mình một lần bạn phải cải tạo hoặc viết test cho đoạn code khó bảo trì: bạn đã làm thế nào?",
        "Có thói quen cụ thể (đặt tên, tách hàm, viết test, tài liệu, review) và minh họa được bằng một ví dụ thật.",
    ),
    (
        "deployment",
        "việc triển khai mô hình và REST API",
        "Bạn đã từng đưa một mô hình hoặc dịch vụ vào chạy thật chưa? Bạn kể mình nghe cách bạn triển khai và cung cấp REST API nhé.",
        "Sau khi huấn luyện xong một mô hình, bạn đưa nó vào sử dụng thật như thế nào, và theo dõi chất lượng sau đó ra sao?",
        "Nói được quy trình triển khai, đóng gói, giám sát và cách xử lý khi mô hình hoạt động kém.",
    ),
    (
        "rest api",
        "việc triển khai mô hình và REST API",
        "Bạn đã từng đưa một mô hình hoặc dịch vụ vào chạy thật chưa? Bạn kể mình nghe cách bạn triển khai và cung cấp REST API nhé.",
        "Sau khi huấn luyện xong một mô hình, bạn đưa nó vào sử dụng thật như thế nào, và theo dõi chất lượng sau đó ra sao?",
        "Nói được quy trình triển khai, đóng gói, giám sát và cách xử lý khi mô hình hoạt động kém.",
    ),
    (
        "dataset",
        "làm việc với dữ liệu thực tế",
        "Bạn đã từng làm việc với dữ liệu thực tế, qua dự án, thực tập hoặc nghiên cứu, chưa? Bạn kể mình nghe về bộ dữ liệu đó nhé.",
        "Dữ liệu thực thường khá lộn xộn. Bạn làm sạch và kiểm tra chất lượng dữ liệu bằng cách nào?",
        "Biết các vấn đề điển hình (thiếu, lệch, nhiễu) và cách xử lý, có ví dụ cụ thể thay vì nói chung.",
    ),
    (
        "backend",
        "phát triển backend/fullstack",
        "CV chưa thấy nói nhiều về mảng backend. Bạn đã từng tự xây dựng hoặc vận hành một dịch vụ backend chưa? Bạn kể mình nghe một ví dụ cụ thể nhé.",
        "Bạn kể giúp mình về một hệ thống backend bạn từng làm: kiến trúc tổng thể ra sao, bạn phụ trách phần nào và gặp khó khăn gì?",
        "Mô tả được kiến trúc, phần việc riêng của mình và một vấn đề thật (hiệu năng, dữ liệu, lỗi) cùng cách xử lý.",
    ),
    (
        "fullstack",
        "phát triển backend/fullstack",
        "CV chưa thấy nói nhiều về mảng fullstack. Bạn đã từng làm cả giao diện lẫn phía máy chủ trong cùng một sản phẩm chưa? Bạn kể mình nghe nhé.",
        "Bạn kể giúp mình về một sản phẩm bạn làm từ giao diện đến phía máy chủ: bạn phụ trách phần nào và gặp khó khăn gì?",
        "Mô tả được toàn bộ luồng, phần việc riêng của mình và một vấn đề thật cùng cách xử lý.",
    ),
    (
        "problem-solving",
        "giải quyết vấn đề",
        "Bạn kể giúp mình về một vấn đề kỹ thuật khó mà bạn từng gặp. Bạn tiếp cận nó thế nào, từ lúc bắt đầu đến khi giải quyết xong?",
        "Khi gặp một bài toán còn mơ hồ, bạn thường bắt đầu từ đâu và biến nó thành các bước cụ thể như thế nào?",
        "Có quy trình rõ ràng (làm rõ yêu cầu, chia nhỏ, thử nghiệm) và nhận ra được cả những sai sót của mình.",
    ),
    (
        "problem solving",
        "giải quyết vấn đề",
        "Bạn kể giúp mình về một vấn đề kỹ thuật khó mà bạn từng gặp. Bạn tiếp cận nó thế nào, từ lúc bắt đầu đến khi giải quyết xong?",
        "Khi gặp một bài toán còn mơ hồ, bạn thường bắt đầu từ đâu và biến nó thành các bước cụ thể như thế nào?",
        "Có quy trình rõ ràng (làm rõ yêu cầu, chia nhỏ, thử nghiệm) và nhận ra được cả những sai sót của mình.",
    ),
    (
        "communicat",
        "trao đổi với người khác về giới hạn và rủi ro kỹ thuật",
        "Khi làm việc với người không chuyên kỹ thuật, bạn giải thích giả định, giới hạn và rủi ro của một giải pháp như thế nào? Cho mình một ví dụ nhé.",
        "Bạn kể giúp mình một lần bạn phải báo tin không vui hoặc giải thích hạn chế kỹ thuật cho người khác: bạn nói thế nào và họ phản ứng ra sao?",
        "Nói rõ ràng và trung thực về rủi ro, biết điều chỉnh cách trình bày theo người nghe.",
    ),
    (
        "docker",
        "Docker và triển khai ứng dụng",
        "Bạn đã từng đóng gói và chạy ứng dụng bằng Docker chưa? Bạn kể mình nghe cách bạn làm nhé.",
        "Khi đóng gói một ứng dụng bằng Docker, bạn quan tâm những điều gì để ứng dụng chạy ổn định và an toàn?",
        "Biết cấu trúc image, quản lý cấu hình và bí mật, kiểm tra sức khỏe dịch vụ; có ví dụ thực tế.",
    ),
    (
        "sql",
        "SQL và cơ sở dữ liệu",
        "Bạn dùng SQL và cơ sở dữ liệu vào những việc gì? Bạn kể mình nghe một truy vấn hoặc thiết kế bảng mà bạn thấy đáng nhớ nhé.",
        "Khi một truy vấn chạy chậm, bạn thường kiểm tra và tối ưu nó như thế nào?",
        "Biết đọc kế hoạch thực thi, dùng chỉ mục hợp lý và đo lại sau khi tối ưu.",
    ),
)
_TOPIC_FALLBACK = {
    "DEGREE": "nền tảng học vấn",
    "TECH": "kỹ năng chuyên môn này",
    "EXPERIENCE": "mảng công việc này",
    "SOFT": "kỹ năng này",
}

# Generic conversational templates, used when the criterion matches no known topic.
_GENERIC = {
    "DEGREE": (
        "CV chưa nói rõ về nền tảng học vấn của bạn. Bạn kể giúp mình về chương trình học và đề tài bạn tâm đắc nhất nhé.",
        "Môn học hoặc đề tài nào trong quá trình học giúp ích nhiều nhất cho công việc của vị trí này?",
        "Nêu được học phần, đồ án hoặc chứng chỉ cụ thể (tên, thời điểm, kết quả) và liên hệ được với công việc thực tế.",
    ),
    "TECH": (
        "Bạn đã từng làm việc liên quan đến {topic} chưa? Bạn kể giúp mình một ví dụ cụ thể nhé.",
        "Bạn kể giúp mình một lần bạn xử lý vấn đề thực tế liên quan đến {topic}: vấn đề là gì, bạn chọn cách nào và kết quả ra sao?",
        "Nêu đúng công cụ, lý do chọn giải pháp, cách kiểm thử và kết quả đo được; không chỉ liệt kê tên công nghệ.",
    ),
    "EXPERIENCE": (
        "Bạn đã từng làm việc liên quan đến {topic} chưa? Bạn kể giúp mình một ví dụ cụ thể nhé.",
        "Bạn kể giúp mình về một dự án gần đây liên quan đến {topic}: bạn phụ trách phần nào, quy mô ra sao và khó khăn lớn nhất là gì?",
        "Phân biệt rõ phần việc của cá nhân với của nhóm; có số liệu hoặc kết quả kiểm chứng được; rút ra được bài học.",
    ),
    "SOFT": (
        "Bạn kể giúp mình một tình huống mà bạn cần dùng {topic}, nhất là khi có bất đồng hoặc áp lực nhé.",
        "Trong tình huống đó bạn xử lý thế nào, và nếu làm lại bạn sẽ thay đổi điều gì?",
        "Câu chuyện có bối cảnh, hành động và kết quả rõ ràng; nhận phần trách nhiệm của mình và biết điều chỉnh.",
    ),
}

# Conversational openers for the evidence-based question; one is picked deterministically per criterion.
_QUOTE_OPENERS = {
    "DEGREE": (
        "Trong CV bạn có ghi “{q}”{ref}. Bạn kể giúp mình về đề tài hoặc đồ án chính được không: bạn giải quyết vấn đề gì và đóng góp riêng của bạn là gì?",
        "Mình thấy CV ghi “{q}”{ref}. Bạn có thể chia sẻ thêm về đề tài này và kết quả bạn đạt được không?",
        "CV của bạn có đề cập “{q}”{ref}. Phần nào trong quá trình đó khiến bạn học được nhiều nhất?",
    ),
    "SOFT": (
        "Trong CV bạn có nhắc tới “{q}”{ref}. Bạn kể giúp mình tình huống đó được không: bạn đã làm gì và kết quả ra sao?",
        "Mình thấy CV ghi “{q}”{ref}. Điều gì khó nhất ở tình huống này, và bạn rút ra bài học gì?",
        "CV của bạn có đề cập “{q}”{ref}. Bạn có thể kể cụ thể hơn về vai trò của bạn không?",
    ),
    "WORK": (
        "Trong CV bạn có nhắc tới “{q}”{ref}. Bạn kể giúp mình dự án đó được không: bạn làm phần nào và kết quả ra sao?",
        "Mình thấy CV ghi “{q}”{ref}. Bạn có thể nói rõ hơn về vai trò của mình, quy mô và kết quả đo được không?",
        "CV của bạn có đề cập “{q}”{ref}. Điều khó nhất bạn gặp ở phần này là gì, và bạn xử lý thế nào?",
    ),
}
_VERIFY_LISTEN = {
    "DEGREE": "Mô tả đề tài mạch lạc, nêu được phương pháp và đóng góp riêng; thời gian và nơi đào tạo khớp với CV.",
    "SOFT": "Câu chuyện có bối cảnh, hành động và kết quả cụ thể; nhận phần trách nhiệm của mình thay vì nói chung chung.",
    "WORK": "Chi tiết khớp với nội dung CV (thời gian, công cụ, số liệu) và phân biệt được phần việc của riêng bạn với của nhóm.",
}


def _topic_entry(name: str):
    low = name.lower()
    for entry in _TOPICS:
        if entry[0] in low:
            return entry
    return None


def _criterion_group(name: str) -> str:
    low = name.lower()
    for group, words in _GROUP_KEYWORDS:
        if any(w in low for w in words):
            return group
    return "EXPERIENCE"


def _clean_quote(quote: Any, limit: int = 100) -> Optional[str]:
    """Sanitise a CV quote for display in a question: no control chars, links, e-mails or phone numbers."""
    if not quote:
        return None
    text_ = _CONTROL_RE.sub(" ", str(quote))
    text_ = _URL_RE.sub("[liên kết]", text_)
    text_ = _EMAIL_RE.sub("[email]", text_)
    text_ = _PHONE_RE.sub("[số điện thoại]", text_)
    text_ = text_.replace("“", "'").replace("”", "'").replace('"', "'")
    text_ = " ".join(text_.split())
    if len(text_) < 3:
        return None
    if len(text_) <= limit:
        return text_
    cut = text_[:limit]
    if " " in cut:
        cut = cut[: cut.rfind(" ")]
    return cut.rstrip(" ,;:-") + "…"


def _page_ref(page_number: Any) -> str:
    return f" (tr.{int(page_number)})" if isinstance(page_number, int) and page_number > 0 else ""


def build_prep_brief(criterion_rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Build an evidence-backed Interview Prep Brief from criterion assessment rows.

    Rows may carry ``quote_verified`` (the quote was matched in the CV text) and ``signoff`` (latest HR
    verdict ``CONFIRMED``/``DISPUTED``). Only verified quotes are cited, and never a quote HR disputed.
    Deterministic: no LLM call, and no candidate contact data is ever written into a question.
    """
    probe_points: list[dict[str, Any]] = []
    strengths: list[dict[str, Any]] = []
    questions: list[dict[str, Any]] = []

    for row in criterion_rows:
        outcome = str(row.get("outcome") or "").upper()
        needs_verify = bool(row.get("requires_verification"))
        name = " ".join(str(row.get("criterion_name") or "").split())
        if not name:
            continue
        category = str(row.get("category") or "MUST_HAVE")
        signoff = str(row.get("signoff") or "").upper() or None
        disputed = signoff == "DISPUTED"
        quote = _clean_quote(row.get("quote")) if (row.get("quote_verified") and not disputed) else None
        raw_quote = _clean_quote(row.get("quote"))
        page_number = row.get("page_number") if quote else None

        if outcome in ("UNCLEAR", "NO_MATCH") or needs_verify:
            if outcome == "UNCLEAR":
                prompt = f"CV chưa nêu rõ bằng chứng cho tiêu chí “{name}” — đề nghị ứng viên trình bày ví dụ thực tế và phạm vi đảm nhận."
                priority = "HIGH" if category == "MUST_HAVE" else "MEDIUM"
            elif outcome == "NO_MATCH":
                prompt = f"Hồ sơ có dấu hiệu chưa đáp ứng “{name}” — xác minh lại kinh nghiệm tương đương hoặc khả năng bù đắp."
                priority = "HIGH" if category == "MUST_HAVE" else "MEDIUM"
            else:
                prompt = f"Bằng chứng cho “{name}” cần xác minh thêm độ sâu thực chiến trong buổi phỏng vấn."
                priority = "MEDIUM"
            probe_points.append(
                {
                    "criterion_id": str(row["criterion_id"]),
                    "criterion_name": name,
                    "category": category,
                    "outcome": outcome,
                    "requires_verification": needs_verify,
                    "priority": priority,
                    "suggested_question": prompt,
                    "evidence_quote": raw_quote,
                    "page_number": row.get("page_number"),
                }
            )
        elif outcome in ("STRONG_MATCH", "MATCH"):
            strengths.append(
                {
                    "criterion_id": str(row["criterion_id"]),
                    "criterion_name": name,
                    "category": category,
                    "outcome": outcome,
                    "evidence_quote": raw_quote,
                    "page_number": row.get("page_number"),
                }
            )
        else:
            continue

        questions.extend(
            _questions_for_criterion(
                criterion_id=str(row["criterion_id"]),
                name=name,
                category=category,
                outcome=outcome,
                needs_verify=needs_verify,
                quote=quote,
                page_number=page_number,
                signoff=signoff,
            )
        )

    probe_points.sort(
        key=lambda item: (0 if item["priority"] == "HIGH" else 1, 0 if item["category"] == "MUST_HAVE" else 1)
    )
    kind_rank = {"GAP": 0, "DEEPEN": 1, "VERIFY": 2}
    questions.sort(key=lambda q: (0 if q["category"] == "MUST_HAVE" else 1, kind_rank[q["kind"]], q["order"]))
    seen: set[str] = set()
    final: list[dict[str, Any]] = []
    for q in questions:
        if q["question"] in seen:
            continue
        seen.add(q["question"])
        q.pop("order", None)
        final.append(q)
        if len(final) >= 12:
            break
    return {
        "probe_points": probe_points[:8],
        "strengths": strengths[:5],
        "probe_count": len(probe_points),
        "strength_count": len(strengths),
        "questions": final,
    }


def _questions_for_criterion(
    *,
    criterion_id: str,
    name: str,
    category: str,
    outcome: str,
    needs_verify: bool,
    quote: Optional[str],
    page_number: Any,
    signoff: Optional[str],
) -> list[dict[str, Any]]:
    group = _criterion_group(name)
    entry = _topic_entry(name)
    if entry:
        topic, gap_q, ask_q, ask_listen = entry[1], entry[2], entry[3], entry[4]
    else:
        topic = _TOPIC_FALLBACK[group]
        gap_t, ask_t, ask_listen = _GENERIC[group]
        gap_q, ask_q = gap_t.format(topic=topic), ask_t.format(topic=topic)
    hr_confirmed = signoff == "CONFIRMED"
    hr_disputed = signoff == "DISPUTED"
    base = {
        "criterion_id": criterion_id,
        "criterion_name": name,
        "category": category,
        "group": group,
        "hr_confirmed": hr_confirmed,
        "hr_disputed": hr_disputed,
    }
    out: list[dict[str, Any]] = []

    if quote:
        style = group if group in ("DEGREE", "SOFT") else "WORK"
        variant = zlib.crc32(criterion_id.encode("utf-8")) % 3
        depth = _QUOTE_OPENERS[style][variant].format(q=quote, ref=_page_ref(page_number))
        if outcome in ("STRONG_MATCH", "MATCH") and not needs_verify:
            kind, listen = "VERIFY", _VERIFY_LISTEN[style]
        else:
            kind = "DEEPEN"
            listen = "Bằng chứng trong CV còn mỏng: nghe ví dụ cụ thể, số liệu và mức độ tự làm; cảnh giác với câu trả lời chung chung."
        out.append(
            {
                **base,
                "kind": kind,
                "question": depth,
                "listen_for": listen,
                "evidence_quote": quote,
                "page_number": page_number,
                "order": 0,
            }
        )
        out.append(
            {
                **base,
                "kind": kind,
                "question": ask_q,
                "listen_for": ask_listen,
                "evidence_quote": None,
                "page_number": None,
                "order": 1,
            }
        )
    elif outcome == "NO_MATCH":
        about = "phần này" if group == "DEGREE" else topic
        question = (
            f"Hồ sơ chưa cho thấy rõ về {about}. Bạn có kinh nghiệm tương đương nào không, "
            "và bạn sẽ bù đắp khoảng trống này như thế nào?"
        )
        listen = (
            "Nêu được kinh nghiệm tương đương có ví dụ cụ thể hoặc kế hoạch học nhanh thực tế; thẳng thắn về giới hạn."
        )
        out.append(
            {
                **base,
                "kind": "GAP",
                "question": question,
                "listen_for": listen,
                "evidence_quote": None,
                "page_number": None,
                "order": 0,
            }
        )
    else:
        out.append(
            {
                **base,
                "kind": "GAP",
                "question": gap_q,
                "listen_for": ask_listen,
                "evidence_quote": None,
                "page_number": None,
                "order": 0,
            }
        )
    return out
