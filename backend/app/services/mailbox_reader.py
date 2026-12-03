"""Đọc thư ứng tuyển qua IMAP — chỉ phần nói chuyện với hộp thư.

Tách khỏi script chạy để phần "quyết định nhập hay không" kiểm được mà không
cần hộp thư thật. Module này không đụng DB và không ghi tệp.

Vì sao IMAP chứ không phải Gmail API: xem `MAIL_INTAKE_*` trong config.py.
"""
from __future__ import annotations

import email
import hashlib
import imaplib
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email import policy
from typing import Any

#: Tên tệp CV hợp lệ. Giữ hẹp: chỉ PDF và DOCX, đúng hai định dạng mà
#: `document_processor.validate_file` xử lý được. Mở rộng ở đây chỉ tạo ra
#: những tệp chắc chắn bị từ chối ở bước sau.
_ALLOWED_EXTENSIONS = (".pdf", ".docx")

#: Thư lớn hơn mức này bị bỏ qua trước khi tải về.
#:
#: Gmail IMAP không cho biết kích thước tệp đính kèm riêng, chỉ có RFC822.SIZE
#: của cả thư. Base64 làm phồng ~37%, nên ngưỡng này rộng hơn
#: `MAX_FILE_SIZE_BYTES` (10MB) một cách có chủ ý; ngưỡng thật vẫn được kiểm ở
#: bước tách tệp.
_MAX_MESSAGE_BYTES = 25_000_000


@dataclass(frozen=True)
class MailEnvelope:
    """Một lá thư đã tải về, chưa diễn giải gì."""

    uid: int
    uid_validity: int
    mailbox_hash: str
    message_id: str
    subject: str
    from_email: str
    raw: bytes


class MailboxError(RuntimeError):
    """Hộp thư không dùng được: cấu hình sai, đăng nhập hỏng, máy chủ im lặng."""


def mailbox_hash(user: str) -> str:
    """Khoá định danh hộp thư, để dedupe không lẫn giữa hai hộp thư khác nhau.

    Băm chứ không lưu nguyên địa chỉ: bảng theo dõi không cần biết hộp thư nào,
    và một bản ghi bị lộ sẽ không tiết lộ địa chỉ nhận CV.
    """
    return hashlib.sha256(f"hra-mail-intake:{user}".encode("utf-8")).hexdigest()


def _decode(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return str(value)


def _header(message, name: str) -> str:
    return re.sub(r"\s+", " ", _decode(message.get(name)).strip())


def choose_attachment(message) -> tuple[str, bytes] | None:
    """Tệp đính kèm CV đầu tiên, hoặc ``None``.

    Chỉ một tệp: mỗi lá thư là một hồ sơ. Lấy nhiều tệp thì phải trả lời câu
    "tệp nào là CV" — câu trả lời đó không có trong thư, và đoán sai thì hệ
    thống chấm điểm một bản scan bảng lương.

    Duỗi ``multipart/mixed`` lồng nhau vì client hay bọc tệp đính kèm trong
    ``multipart/related`` hoặc ``message/rfc822`` chuyển tiếp.
    """
    if not message.is_multipart():
        return None
    for part in message.walk():
        if part.get_content_disposition() != "attachment":
            continue
        filename = _decode(part.get_filename()).strip()
        if not filename:
            continue
        lowered = filename.lower()
        if not lowered.endswith(_ALLOWED_EXTENSIONS):
            continue
        payload = part.get_payload(decode=True)
        if not payload:
            continue
        # Giữ nguyên tên tệp để HR nhìn thấy đúng thứ ứng viên đặt.
        return filename, payload
    return None


def _parse(raw: bytes) -> tuple[str, str, tuple[str, bytes] | None]:
    message = email.message_from_bytes(raw, policy=policy.default)
    if message.defects:
        raise ValueError("MALFORMED")
    sender = email.utils.parseaddr(_header(message, "From"))[1]
    if not sender or "@" not in sender:
        raise ValueError("NO_SENDER")
    return _header(message, "Subject"), sender.strip().lower(), choose_attachment(message)


def open_mailbox(host: str, port: int, user: str, password: str, mailbox: str) -> imaplib.IMAP4_SSL:
    """Đăng nhập và chọn hộp thư, chế độ CHỈ ĐỌC.

    ``readonly=True`` là ràng buộc thật, không phải trang trí: nó khiến mọi lệnh
    ghi (đánh dấu đã đọc, xoá, di chuyển) bị máy chủ từ chối. Việc nhập hồ sơ
    không được phép thay đổi hộp thư của công ty — HR vẫn phải thấy mọi thư ở
    trạng thái như họ để lại.
    """
    if not user or not password:
        raise MailboxError("Chưa cấu hình MAIL_INTAKE_IMAP_USER/PASSWORD")
    try:
        client = imaplib.IMAP4_SSL(host, port)
    except OSError as exc:
        raise MailboxError(f"Không kết nối được {host}:{port} ({type(exc).__name__})") from None
    try:
        client.login(user, password)
    except imaplib.IMAP4.error:
        # Không đưa `exc` vào thông điệp: nó có thể chứa phản hồi của máy chủ
        # kèm chi tiết xác thực.
        client.logout()
        raise MailboxError("Đăng nhập hộp thư thất bại") from None
    status, detail = client.select(mailbox, readonly=True)
    if status != "OK":
        client.logout()
        raise MailboxError(f"Không mở được hộp thư {mailbox!r}")
    return client


def uid_validity(client: imaplib.IMAP4_SSL) -> int:
    """UIDVALIDITY của hộp thư đang chọn.

    Cần để dedupe: khi máy chủ đánh lại số thứ tự, UID cũ trỏ sang thư khác.
    """
    status, values = client.response("UIDVALIDITY")
    if status != "UIDVALIDITY" or not values or not values[0]:
        raise MailboxError("Máy chủ không trả UIDVALIDITY")
    try:
        return int(values[0])
    except (TypeError, ValueError):
        raise MailboxError("UIDVALIDITY không phải số") from None


def list_uids(client: imaplib.IMAP4_SSL, lookback_days: int, limit: int,
              now: datetime | None = None) -> list[int]:
    """UID các thư trong ``lookback_days`` ngày gần đây, cũ nhất trước.

    ``SINCE`` của IMAP chỉ có độ phân giải NGÀY, nên trừ thêm một ngày để không
    bỏ sót thư tới sát nửa đêm. Xử lý cũ nhất trước để hai lần chạy liên tiếp
    không đảo thứ tự hồ sơ trong hàng đợi.
    """
    since = (now or datetime.now(UTC)) - timedelta(days=max(1, lookback_days) + 1)
    status, data = client.uid("SEARCH", None, "SINCE", since.strftime("%d-%b-%Y"))
    if status != "OK":
        raise MailboxError("Tìm thư thất bại")
    raw = b" ".join(part for part in data if part)
    uids = []
    for token in raw.split():
        try:
            uids.append(int(token))
        except ValueError:
            continue
    return sorted(uids)[: max(0, limit)]


def fetch(client: imaplib.IMAP4_SSL, uid: int, mailbox_hash_value: str,
          uid_validity_value: int) -> tuple[MailEnvelope | None, str]:
    """Tải một lá thư.

    Trả ``(envelope, '')`` khi đọc được, hoặc ``(None, reason)`` với ``reason``
    là một trong ``MESSAGE_TOO_LARGE``, ``MALFORMED``, ``NO_SENDER``,
    ``NO_ATTACHMENT``. Lý do là mã ổn định để lưu vào hàng đợi review, không
    phải câu tiếng Việt.
    """
    status, meta = client.uid("FETCH", str(uid), "(RFC822.SIZE)")
    if status == "OK" and meta and meta[0]:
        size_match = re.search(rb"RFC822\.SIZE\s+(\d+)", meta[0] if isinstance(meta[0], bytes) else b"")
        if size_match and int(size_match.group(1)) > _MAX_MESSAGE_BYTES:
            # Không tải về: một thư 80MB làm hỏng cả lần chạy.
            return None, "MESSAGE_TOO_LARGE"

    status, data = client.uid("FETCH", str(uid), "(RFC822)")
    if status != "OK" or not data or not isinstance(data[0], tuple) or len(data[0]) < 2:
        return None, "MALFORMED"
    raw = data[0][1]
    if not isinstance(raw, bytes) or not raw:
        return None, "MALFORMED"

    try:
        subject, sender, attachment = _parse(raw)
    except ValueError as exc:
        return None, str(exc)

    # Khoá định danh lấy từ Message-ID khi có, vì nó ổn định qua mọi lần đọc;
    # UID chỉ ổn định trong một UIDVALIDITY. Có cả hai trong khoá để đổi máy
    # chủ vẫn không nhập trùng.
    parsed = email.message_from_bytes(raw, policy=policy.default)
    message_id = _header(parsed, "Message-ID") or f"uid:{uid_validity_value}:{uid}"
    envelope = MailEnvelope(
        uid=uid,
        uid_validity=uid_validity_value,
        mailbox_hash=mailbox_hash_value,
        message_id=message_id[:200],
        subject=subject,
        from_email=sender,
        raw=raw,
    )
    if attachment is None:
        return None, "NO_ATTACHMENT"
    return envelope, ""


def attachment_of(envelope: MailEnvelope) -> tuple[str, bytes]:
    """Tệp CV của một envelope đã đọc được.

    Đọc lại từ ``raw`` thay vì mang theo trong envelope: bytes đính kèm gấp ~1.4
    lần kích thước tệp, và hàng đợi chỉ cần envelope để quyết định.
    """
    subject, _sender, attachment = _parse(envelope.raw)
    if attachment is None:
        raise ValueError("NO_ATTACHMENT")
    return attachment
