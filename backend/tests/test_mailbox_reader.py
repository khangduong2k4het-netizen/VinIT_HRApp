"""Đọc thư IMAP: tách tệp đính kèm, lấy người gửi, các ca hỏng.

Không cần hộp thư thật: mọi test ở đây dựng email bằng bytes MIME, đúng dạng
mà máy chủ IMAP trả về. Đó là lý do phần này tách khỏi script chạy.
"""
import email.message

import pytest

from app.services.mailbox_reader import (
    MailEnvelope,
    _parse,
    attachment_of,
    choose_attachment,
    mailbox_hash,
)


def _build(subject, sender, attachment_name=None, payload=b"%PDF-1.4 test",
           content_type="application/pdf", extra_parts=()):
    message = email.message.EmailMessage()
    message["Subject"] = subject
    message["From"] = sender
    message["Message-ID"] = "<abc@example.test>"
    message.set_content("Em gửi CV ạ.")
    for name, data, part_type in extra_parts:
        message.add_attachment(data, maintype="application", subtype="octet-stream",
                               filename=name, params={"type": part_type})
    if attachment_name is not None:
        message.add_attachment(payload, maintype="application",
                               subtype=content_type.split("/")[-1],
                               filename=attachment_name)
    return message.as_bytes()


# ------------------------------------------------------------ chọn tệp
def test_picks_the_pdf_attachment():
    subject, sender, attachment = _parse(_build("Ứng tuyển IT-0001", "a@example.test", "CV.pdf"))
    assert subject == "Ứng tuyển IT-0001"
    assert sender == "a@example.test"
    assert attachment is not None
    name, data = attachment
    assert name == "CV.pdf"
    assert data.startswith(b"%PDF")


def test_ignores_images_and_takes_the_cv():
    """Ứng viên hay đính ảnh chân dung kèm CV.

    Lấy tệp đầu tiên sẽ chấm điểm một tấm ảnh.
    """
    raw = _build("IT-0001", "a@example.test", "CV.docx", b"PK\x03\x04docx",
                 content_type="application/docx",
                 extra_parts=[("anh.jpg", b"\xff\xd8\xff\xe0", "image/jpeg")])
    _subject, _sender, attachment = _parse(raw)
    assert attachment is not None
    assert attachment[0] == "CV.docx"


def test_mail_without_a_cv_attachment_has_no_attachment():
    _subject, _sender, attachment = _parse(_build("Hỏi thăm", "a@example.test"))
    assert attachment is None


def test_attachment_with_an_unsupported_extension_is_not_a_cv():
    """Chỉ PDF và DOCX. `.zip` có thể chứa bất cứ thứ gì, `.exe` thì càng không."""
    for name in ("CV.zip", "CV.exe", "CV.txt"):
        message = email.message.EmailMessage()
        message["Subject"] = "IT-0001"
        message["From"] = "a@example.test"
        message.add_attachment(b"data", maintype="application", subtype="octet-stream",
                               filename=name)
        assert choose_attachment(message) is None, name


def test_uppercase_extension_still_counts():
    _subject, _sender, attachment = _parse(_build("IT-0001", "a@example.test", "CV.PDF"))
    assert attachment is not None and attachment[0] == "CV.PDF"


# ------------------------------------------------------------ người gửi
def test_sender_is_lowercased_and_extracted_from_a_display_name():
    """"Nguyễn Văn A <A@Example.Test>" phải thành một email so sánh được."""
    _subject, sender, _ = _parse(_build("IT-0001", "Nguyễn Văn A <A@Example.Test>", "CV.pdf"))
    assert sender == "a@example.test"


def test_mail_without_a_usable_sender_is_rejected():
    """Không có email người gửi thì không thể tạo hồ sơ có liên hệ."""
    message = email.message.EmailMessage()
    message["Subject"] = "IT-0001"
    message.set_content("x")
    raw = message.as_bytes()
    with pytest.raises(ValueError, match="NO_SENDER"):
        _parse(raw)


# ------------------------------------------------------------ dedupe
def test_mailbox_hash_is_stable_and_does_not_leak_the_address():
    first = mailbox_hash("tuyendung@congty.vn")
    assert first == mailbox_hash("tuyendung@congty.vn")
    assert first != mailbox_hash("khac@congty.vn")
    assert "congty" not in first
    assert len(first) == 64


def test_attachment_of_returns_the_same_bytes_as_parse():
    raw = _build("IT-0001", "a@example.test", "CV.pdf", b"%PDF-1.4 noi dung that")
    envelope = MailEnvelope(uid=1, uid_validity=2, mailbox_hash="a" * 64,
                            message_id="<abc@example.test>", subject="IT-0001",
                            from_email="a@example.test", raw=raw)
    name, data = attachment_of(envelope)
    assert name == "CV.pdf"
    assert data == b"%PDF-1.4 noi dung that"
