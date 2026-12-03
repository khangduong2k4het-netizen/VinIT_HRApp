#!/usr/bin/env python3
"""Nhận CV từ hộp thư tuyển dụng: đọc IMAP, tạo hồ sơ, để worker tự chấm điểm.

Chạy bằng cron, mỗi 2 phút:

    */2 * * * * cd /home/ubuntu/hra && backend/.venv/bin/python \\
        backend/scripts/mail_intake_pull.py --confirm-live >> /var/log/hra-mail.log 2>&1

Vì sao cron chứ không phải một process thường trực: một script chạy rồi thoát
thì không có trạng thái sống để hỏng. Cron chết thì lần sau chạy lại; IMAP
IDLE rớt kết nối lúc 3 giờ sáng thì không ai biết cho tới khi có người xem log.
Độ trễ 2 phút không ai cảm nhận được trong tuyển dụng.

Script này KHÔNG tự chấm điểm. Nó ghi hồ sơ + một `operations` PENDING, và
worker (`app/workers/processor.py`, poll 5 giây) nhặt lấy. Đó là toàn bộ phần
"tự động" của luồng: hạ tầng đó đã chạy sẵn cho form công khai.

Mặc định là CHẠY THỬ: in ra sẽ làm gì, không ghi gì. `--confirm-live` mới ghi.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, uuid4, uuid5

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import imaplib  # noqa: E402

from sqlalchemy import text  # noqa: E402

from app.api.careers_intake import _commit_intake, _fingerprint  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.core.logging import get_logger  # noqa: E402
from app.db.database import SessionLocal  # noqa: E402
from app.services import mailbox_reader  # noqa: E402
from app.services.careers_storage import destination  # noqa: E402
from app.services.document_processor import document_processor  # noqa: E402
from app.services.malware_scan import ScanVerdict, scan_bytes  # noqa: E402
from app.services.mail_intake import (  # noqa: E402
    fingerprint_source,
    pick_position,
    position_readiness,
)

logger = get_logger(__name__)


# --------------------------------------------------------------------------- db
def known_position_codes(db) -> set[str]:
    rows = db.execute(text("SELECT position_code FROM app_private.positions")).all()
    return {str(row[0]).strip().upper() for row in rows if row[0]}


def load_position(db, code: str) -> dict[str, Any] | None:
    """Trạng thái vị trí, dùng đúng các điều kiện mà `_commit_intake` sẽ kiểm.

    Đọc trước ở đây không phải để thay thế bước kiểm trong `_commit_intake` —
    bước đó vẫn chạy và vẫn là nguồn sự thật. Đọc trước để một vị trí đã đóng
    được ghi lại thành một lý do rõ ràng trong hàng đợi, thay vì thành một lỗi
    404 giữa vòng lặp.
    """
    row = db.execute(text("""
        SELECT p.position_id, p.status,
               p.application_deadline_at > clock_timestamp() AS deadline_ok,
               EXISTS (
                   SELECT 1 FROM app_private.criteria_versions c
                   WHERE c.position_id = p.position_id AND c.status = 'APPROVED'
                     AND c.jd_version_id = (
                         SELECT jd_version_id FROM app_private.jd_versions
                         WHERE position_id = p.position_id
                         ORDER BY version_number DESC LIMIT 1)
               ) AS has_approved_criteria
        FROM app_private.positions p
        WHERE upper(p.position_code) = :code
    """), {"code": code.upper()}).mappings().first()
    return dict(row) if row else None


def prior_application(db, position_id: Any, email: str) -> str | None:
    """Hồ sơ đã có của cùng email cho cùng vị trí, nếu có.

    Vì sao chặn ở đây: ứng viên nộp lại vì tưởng thư trước bị thất lạc là chuyện
    thường. Tạo hồ sơ thứ hai cho cùng một người trong cùng một vị trí làm hỏng
    bảng xếp hạng — hai dòng cho một người, và HR phải tự phát hiện.
    """
    row = db.execute(text("""
        SELECT a.application_id FROM app_private.applications a
        JOIN app_private.application_identities i ON i.application_id = a.application_id
        WHERE a.position_id = :pos AND lower(i.email) = :email
        LIMIT 1
    """), {"pos": str(position_id), "email": email.lower()}).scalar_one_or_none()
    return str(row) if row else None


# ------------------------------------------------------------------ recording
def record(db, *, mailbox: str, envelope, status: str, reason: str | None,
           position_code: str | None = None, application_id: str | None = None) -> str:
    """Ghi hoặc cập nhật dòng theo dõi cho một lá thư. Trả về ``receipt_id``.

    ``ON CONFLICT`` cập nhật thay vì bỏ qua: một lá thư từng là REVIEW (ví dụ
    chưa quét được virus vì clamd chết) phải được chuyển sang ACCEPTED khi lần
    chạy sau thành công. Bỏ qua thì nó kẹt ở REVIEW vĩnh viễn.
    """
    receipt = db.execute(text("""
        INSERT INTO app_private.mail_intake_messages
            (mailbox_hash, uid_validity, uid, message_id, status, reason, position_code, application_id)
        VALUES (:mailbox, :uidv, :uid, :mid, :status, :reason, :code, :app)
        ON CONFLICT (mailbox_hash, uid_validity, uid) DO UPDATE
            SET status = EXCLUDED.status,
                reason = EXCLUDED.reason,
                position_code = COALESCE(EXCLUDED.position_code, mail_intake_messages.position_code),
                application_id = COALESCE(EXCLUDED.application_id, mail_intake_messages.application_id),
                updated_at = clock_timestamp()
        RETURNING receipt_id
    """), {
        "mailbox": mailbox, "uidv": envelope.uid_validity, "uid": envelope.uid,
        "mid": envelope.message_id, "status": status, "reason": reason,
        "code": position_code, "app": application_id,
    }).scalar_one()
    return str(receipt)


def already_settled(db, mailbox: str, envelope) -> str | None:
    """Trạng thái cũ nếu lá thư này đã xử lý xong và không cần làm lại."""
    row = db.execute(text("""
        SELECT status FROM app_private.mail_intake_messages
        WHERE mailbox_hash = :mailbox AND uid_validity = :uidv AND uid = :uid
    """), {"mailbox": mailbox, "uidv": envelope.uid_validity, "uid": envelope.uid}).scalar_one_or_none()
    # REVIEW và FAILED phải được thử lại: REVIEW có thể do clamd tạm chết, và
    # FAILED là lỗi tạm thời theo định nghĩa.
    if row in ("ACCEPTED", "DUPLICATE"):
        return str(row)
    return None


# ------------------------------------------------------------------- one mail
def process_envelope(db, envelope, mailbox: str, *, dry_run: bool
                     ) -> tuple[str, str, str | None, str | None]:
    """Xử lý một lá thư. Trả ``(status, reason, application_id, position_code)``."""
    settled = already_settled(db, mailbox, envelope)
    if settled:
        return settled, "ALREADY_HANDLED", None, None

    codes = known_position_codes(db)
    code, reason = pick_position(envelope.subject, "", codes)
    if code is None:
        # Thử phần thân trước khi bỏ cuộc: nhiều ứng viên viết mã trong nội thư
        # chứ không phải tiêu đề.
        subject_text, body_text = _split_body(envelope)
        if body_text:
            code, reason = pick_position(subject_text, body_text, codes)
    if code is None:
        return "REVIEW", reason, None, None

    position = load_position(db, code)
    ready, why = position_readiness(position)
    if not ready:
        return "REVIEW", why, None, code

    existing = prior_application(db, position["position_id"], envelope.from_email)
    if existing:
        return "DUPLICATE", "SAME_CANDIDATE_SAME_POSITION", existing, code

    try:
        filename, data = mailbox_reader.attachment_of(envelope)
    except ValueError:
        return "REVIEW", "NO_ATTACHMENT", None, code

    if len(data) > settings.MAX_FILE_SIZE_BYTES:
        return "REVIEW", "ATTACHMENT_TOO_LARGE", None, code

    verdict = scan_bytes(data, socket_path=settings.CLAMAV_UNIX_SOCKET,
                         max_bytes=settings.MAX_FILE_SIZE_BYTES)
    if verdict == ScanVerdict.INFECTED:
        return "REVIEW", "MALWARE", None, code
    if verdict != ScanVerdict.CLEAN and not settings.MAIL_INTAKE_ALLOW_UNSCANNED:
        # Fail-closed. CV là tệp do người lạ gửi; không quét được thì để HR tải
        # tay, chậm một chút nhưng không đưa tệp chưa kiểm vào hệ thống.
        return "REVIEW", "ANTIVIRUS_UNAVAILABLE", None, code

    try:
        mime = asyncio.run(document_processor.validate_file(data, filename, "application/octet-stream"))
    except Exception:  # noqa: BLE001 - FileValidationError và biến thể
        return "REVIEW", "ATTACHMENT_INVALID", None, code

    if dry_run:
        return "ACCEPTED", "DRY_RUN", None, code

    request_id = uuid5(NAMESPACE_URL, fingerprint_source(mailbox, envelope.uid_validity, envelope.uid))
    name = _display_name(envelope)
    digest = _fingerprint(request_id, position["position_id"], name, envelope.from_email,
                          "", filename, data, "")
    ext = ".pdf" if mime == "application/pdf" else ".docx"
    path = f"careers/{position['position_id']}/{uuid4()}{ext}"
    backend, bucket, identity = destination()
    try:
        _commit_intake(str(position["position_id"]), str(request_id), digest, path,
                       name, envelope.from_email, "", filename, data, mime,
                       "application/octet-stream", False, "",
                       backend, bucket, identity, source="EMAIL",
                       unscanned=verdict != ScanVerdict.CLEAN)
    except Exception as exc:  # noqa: BLE001
        # Lỗi tạm thời (Storage/DB/409 vị trí đang xử lý) — lần chạy sau thử lại.
        logger.warning("Mail intake commit failed", error_type=type(exc).__name__)
        return "FAILED", "COMMIT_FAILED", None, code

    application = db.execute(text("""
        SELECT application_id FROM app_private.careers_intake_receipts
        WHERE request_id = :id AND state = 'COMMITTED'
    """), {"id": str(request_id)}).scalar_one_or_none()
    if not application:
        return "FAILED", "INTAKE_UNAVAILABLE", None, code
    return "ACCEPTED", "", str(application), code


def _display_name(envelope) -> str:
    """Tên hiển thị ban đầu: phần trước ``@`` của địa chỉ người gửi.

    Đây là nhãn TẠM. Tên thật được worker lấy từ CV và kiểm chứng lại bằng
    `_verified_candidate_name` — chỉ nhận khi tên đó thật sự có trong văn bản
    CV. Không dùng phần tên trong header ``From`` vì đó là chuỗi tuỳ ý người
    gửi đặt, có thể là cả một câu quảng cáo.
    """
    local = envelope.from_email.split("@")[0][:80].strip()
    return local or "Chưa rõ tên"


def _split_body(envelope) -> tuple[str, str]:
    """``(subject, body_text)`` của lá thư, body đã cắt ngắn."""
    import email
    from email import policy
    message = email.message_from_bytes(envelope.raw, policy=policy.default)
    subject = str(message.get("Subject") or "")
    body = ""
    if message.is_multipart():
        for part in message.walk():
            if part.get_content_type() == "text/plain" and part.get_content_disposition() != "attachment":
                try:
                    body = str(part.get_content())
                except (LookupError, ValueError):
                    body = ""
                break
    elif message.get_content_type() == "text/plain":
        try:
            body = str(message.get_content())
        except (LookupError, ValueError):
            body = ""
    return subject, body


# ------------------------------------------------------------------------ run
def run(confirm_live: bool) -> dict[str, Any]:
    if not settings.MAIL_INTAKE_ENABLED:
        return {"error": "MAIL_INTAKE_ENABLED is false"}

    mailbox = mailbox_reader.mailbox_hash(settings.MAIL_INTAKE_IMAP_USER)
    summary: dict[str, Any] = {"dry_run": not confirm_live, "seen": 0,
                               "accepted": 0, "review": 0, "duplicate": 0, "failed": 0,
                               "wall_clock_violations": []}
    try:
        client = mailbox_reader.open_mailbox(
            settings.MAIL_INTAKE_IMAP_HOST, settings.MAIL_INTAKE_IMAP_PORT,
            settings.MAIL_INTAKE_IMAP_USER, settings.MAIL_INTAKE_IMAP_PASSWORD,
            settings.MAIL_INTAKE_MAILBOX)
    except mailbox_reader.MailboxError as exc:
        return {"error": str(exc)}
    try:
        uidv = mailbox_reader.uid_validity(client)
        uids = mailbox_reader.list_uids(client, settings.MAIL_INTAKE_LOOKBACK_DAYS,
                                        settings.MAIL_INTAKE_BATCH_LIMIT)
        for uid in uids:
            summary["seen"] += 1
            envelope, reason = mailbox_reader.fetch(client, uid, mailbox, uidv)
            if envelope is None:
                # Không có envelope thì vẫn phải để lại dấu vết: một lá thư
                # không đọc được mà im lặng bỏ qua là một hồ sơ mất tích.
                db = SessionLocal()
                try:
                    db.execute(text("""
                        INSERT INTO app_private.mail_intake_messages
                            (mailbox_hash, uid_validity, uid, message_id, status, reason)
                        VALUES (:m, :v, :u, :mid, 'REVIEW', :reason)
                        ON CONFLICT (mailbox_hash, uid_validity, uid) DO UPDATE
                            SET status = 'REVIEW', reason = EXCLUDED.reason,
                                updated_at = clock_timestamp()
                    """), {"m": mailbox, "v": uidv, "u": uid, "mid": f"uid:{uidv}:{uid}",
                           "reason": reason})
                    db.commit()
                finally:
                    db.close()
                summary["review"] += 1
                continue

            db = SessionLocal()
            try:
                status, reason, app_id, code = process_envelope(
                    db, envelope, mailbox, dry_run=not confirm_live)
                if confirm_live:
                    record(db, mailbox=mailbox, envelope=envelope, status=status,
                           reason=reason or None, position_code=code, application_id=app_id)
                    db.execute(text("""
                        INSERT INTO app_private.audit_events
                            (actor_user_id, action_type, object_type, object_id, outcome, metadata)
                        VALUES (NULL, 'MAIL_INTAKE_PROCESS', 'MAIL_INTAKE_RECEIPT', :id, 'SUCCESS',
                                jsonb_build_object('status', CAST(:status AS text),
                                                   'reason', CAST(:reason AS text)))
                    """), {"id": str(uuid5(NAMESPACE_URL, fingerprint_source(mailbox, envelope.uid_validity, envelope.uid))),
                           "status": status, "reason": reason or ""})
                    db.commit()
                key = {"ACCEPTED": "accepted", "REVIEW": "review",
                       "DUPLICATE": "duplicate", "FAILED": "failed"}.get(status)
                if key:
                    summary[key] += 1
            finally:
                db.close()
    finally:
        try:
            client.logout()
        except imaplib.IMAP4.error:
            pass
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm-live", action="store_true",
                        help="ghi thật vào DB; bỏ trống để chỉ xem sẽ làm gì")
    args = parser.parse_args()
    if not args.confirm_live:
        print(f"[{datetime.now(UTC).isoformat()}] chế độ chạy thử (không ghi gì)")
    result = run(args.confirm_live)
    print(json.dumps(result, ensure_ascii=False))
    return 1 if result.get("error") else 0


if __name__ == "__main__":
    raise SystemExit(main())
