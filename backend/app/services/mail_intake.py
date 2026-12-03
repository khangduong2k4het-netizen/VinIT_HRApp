"""Nhận diện một email ứng tuyển từ hộp thư: nội dung này ứng với vị trí nào.

Tách khỏi script IMAP để kiểm được bằng `pytest` mà không cần hộp thư thật, và
để luật "một email là một hồ sơ" nằm gọn trong một hàm thuần thay vì rải khắp
một script có vòng lặp mạng.

Vì sao nhận diện bằng MÃ VỊ TRÍ
------------------------------
Đây là thứ hạn chế sai sót nhiều nhất trong cả luồng, nên đáng nói rõ.

Một hộp thư riêng để nhận CV vẫn nhận được thứ khác: hoá đơn, thư hỏi thăm,
spam, và quan trọng nhất là **thư nội bộ** — chính HR gửi nhau CV đính kèm.
Nếu luật là "có tệp đính kèm thì nhập", hệ thống sẽ nuốt hết. Mã vị trí là
ràng buộc duy nhất trả lời được câu "ứng viên này nộp cho vị trí NÀO", và không
có câu trả lời đó thì không thể tạo hồ sơ đúng chỗ.

Vì sao KHÔNG đoán khi mã không rõ
---------------------------------
Khi thư không có mã, hoặc có hai mã, hoặc mã trỏ tới vị trí đã đóng, ta KHÔNG
chọn "vị trí gần nhất" hay "vị trí đang mở duy nhất". Chấm điểm một CV vào
sai vị trí tệ hơn nhiều việc để nó trong hàng đợi cho HR xem: hồ sơ sai vị trí
len vào danh sách xếp hạng và đẩy một ứng viên thật xuống, mà không ai biết.
"""
from __future__ import annotations

import re
from typing import Any, Iterable, Mapping

#: Mã vị trí do hệ thống sinh, dạng `IT-0001` (xem `departments.render_position_code`).
#:
#: Tiền tố là chữ cái (2–10 ký tự, cho phép `_`), rồi `-`, rồi 1–6 chữ số.
#:
#: Pattern này CHỈ dùng để tìm ứng viên, không phải để quyết định: mọi kết quả
#: còn phải khớp với mã có thật trong DB mới được tính (xem `pick_position`).
#: Nhờ vậy "COVID-19" hay "ISO-9001" tự rơi ra ở bước sau, và ta không phải viết
#: một danh sách đen những từ giống mã — danh sách đó sẽ không bao giờ đủ.
#:
#: Không siết thêm bằng cách đòi >= 2 chữ số: cách đó vẫn khớp "COVID-19"
#: (tiền tố `COVID`) nên không giải quyết được gì, chỉ làm luật khó đọc.
_CODE_PATTERN = re.compile(r"\b([A-Za-z][A-Za-z_]{1,9})-(\d{1,6})\b")

#: Bao nhiêu ký tự đầu của thư được đem đi tìm mã.
#:
#: Giới hạn có chủ ý: chữ ký email hay trích dẫn thư cũ nằm ở cuối, và một chuỗi
#: kiểu "RE: IT-0001" bị trích xuống đáy một cuộc trao đổi dài không phải là
#: tuyên bố của người gửi hôm nay. Đọc quá nhiều làm tăng khả năng bắt nhầm mã
#: của thư trước đó.
_HEAD_CHARS = 4000


def find_position_codes(text: str, known_codes: Iterable[str] | None = None) -> list[str]:
    """Mọi mã vị trí xuất hiện trong ``text``, đã chuẩn hoá và không trùng.

    Chuẩn hoá về chữ HOA vì mã trong DB là chữ hoa; ứng viên gõ `it-0001` vẫn
    phải khớp. Giữ thứ tự xuất hiện để thông báo lỗi đọc được như thứ tự người
    gửi viết.

    ``known_codes`` — mã có thật trong DB. Khi truyền vào, chỉ những mã khớp mới
    được trả về, và đó là chế độ dùng thật: nó biến một phép so chuỗi thành một
    phép tra cứu, nên "COVID-19" hay "ISO-9001" tự rơi ra mà không cần danh sách
    đen — thứ không bao giờ đủ.

    Bỏ trống ``known_codes`` để lấy mọi chuỗi *trông giống* mã; chỉ dùng cho
    chẩn đoán và test, không dùng để quyết định nhập hay không.
    """
    known = None if known_codes is None else {
        str(code).strip().upper() for code in known_codes if code
    }
    found: list[str] = []
    for match in _CODE_PATTERN.finditer(text or ""):
        code = f"{match.group(1)}-{match.group(2)}".upper()
        if known is not None and code not in known:
            continue
        if code not in found:
            found.append(code)
    return found


def pick_position(
    subject: str,
    body: str,
    known_codes: Iterable[str],
) -> tuple[str | None, str]:
    """Chọn đúng một vị trí cho email này, hoặc giải thích vì sao không chọn được.

    Trả ``(code, '')`` khi chọn được, ngược lại ``(None, reason)`` với ``reason``
    là mã lý do ổn định để lưu vào DB và hiển thị trong hàng đợi review — không
    phải một câu tiếng Việt, vì nó được so sánh trong test và trong truy vấn.

    Tiêu đề được ưu tiên hơn thân thư: đó là chỗ người gửi cố ý khai báo, còn
    thân thư có thể nhắc tới nhiều vị trí khác nhau khi ứng viên nộp nhiều chỗ.
    """
    known = {str(code).strip().upper() for code in known_codes if code}
    head = (body or "")[:_HEAD_CHARS]

    for scope, text in (("subject", subject or ""), ("body", head)):
        # Mọi chuỗi trông giống mã (chưa lọc theo DB) để phân biệt "không gõ mã"
        # với "gõ sai mã" — hai chuyện khác nhau và cần lý do khác nhau.
        looks_like = find_position_codes(text)
        if not looks_like:
            continue
        matched = [code for code in looks_like if code in known]
        if not matched:
            # Có mã nhưng không phải mã của hệ thống này. Khác hẳn với "không có
            # mã": ứng viên đã cố gắng khai báo và gõ sai hoặc chép mã của nơi
            # khác, nên lý do phải nói ra được điều đó.
            return None, f"UNKNOWN_CODE_{scope.upper()}"
        if len(matched) > 1:
            # Hai vị trí trong cùng một thư: không biết ý người gửi. Chọn một
            # trong hai là đoán, mà đoán sai thì hồ sơ nằm ở sai danh sách xếp
            # hạng và đẩy ứng viên khác xuống.
            return None, f"AMBIGUOUS_CODE_{scope.upper()}"
        return matched[0], ""

    return None, "NO_POSITION_CODE"


def position_readiness(position: Mapping[str, Any] | None) -> tuple[bool, str]:
    """Vị trí này có nhận hồ sơ qua email không.

    Điều kiện phải khớp `careers_intake._commit_intake`, nếu không thì script sẽ
    nhận thư rồi mới bị 404 ở bước ghi, và mỗi lá thư thành một lỗi thay vì một
    lý do rõ ràng nằm trong hàng đợi review.
    """
    if not position:
        return False, "POSITION_NOT_FOUND"
    status = str(position.get("status") or "").strip().upper()
    if status != "OPEN":
        return False, "POSITION_CLOSED"
    deadline_ok = position.get("deadline_ok")
    if deadline_ok is False:
        return False, "POSITION_DEADLINE_PASSED"
    if position.get("has_approved_criteria") is False:
        return False, "POSITION_NOT_READY"
    return True, ""


def fingerprint_source(mailbox_hash: str, uid_validity: int | str, uid: int | str) -> str:
    """Khoá định danh một lá thư trong hộp thư IMAP.

    Dùng ``UIDVALIDITY`` cùng ``UID``, không chỉ ``UID``: khi máy chủ IMAP đánh
    lại số thứ tự (chuyện xảy ra thật, khi di trú hộp thư), UID 12 hôm qua và
    UID 12 hôm nay là hai lá thư khác nhau. Bỏ `UIDVALIDITY` thì hoặc nhập
    trùng, hoặc bỏ sót — cả hai đều im lặng.

    Message-ID không dùng làm khoá vì nó do người gửi đặt và có thể trùng giữa
    hai lá thư khác nhau; nó chỉ là thông tin phụ để tra cứu.
    """
    return f"{mailbox_hash}:{int(uid_validity)}:{int(uid)}"
