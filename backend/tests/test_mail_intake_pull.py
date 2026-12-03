"""Luồng quyết định của `mail_intake_pull`: lá thư nào thành hồ sơ, lá nào vào hàng đợi.

Không cần hộp thư và không cần PostgreSQL: DB được giả bằng một lớp ghi lại
truy vấn. Đó là cách kiểm được phần nguy hiểm nhất — quyết định tạo hồ sơ thật
từ thư của người lạ — mà không phải dựng cả một hệ thống.
"""
import email.message
import importlib.util
from pathlib import Path

import pytest

from app.services.mailbox_reader import MailEnvelope

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "mail_intake_pull.py"


@pytest.fixture(scope="module")
def pull():
    spec = importlib.util.spec_from_file_location("mail_intake_pull", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def clean_scanner(monkeypatch, pull):
    """Máy quét trả CLEAN. Hành vi fail-closed được kiểm riêng ở dưới."""
    from app.services.malware_scan import ScanVerdict
    monkeypatch.setattr(pull, "scan_bytes", lambda *a, **k: ScanVerdict.CLEAN)
    monkeypatch.setattr(pull, "destination", lambda: ("supabase", "bucket", "identity"))



def _envelope(subject="Ứng tuyển IT-0001", sender="candidate@example.test",
              body="Em gửi CV ạ.", attachment=("CV.pdf", b"%PDF-1.4 x")):
    message = email.message.EmailMessage()
    message["Subject"] = subject
    message["From"] = sender
    message["Message-ID"] = "<m1@example.test>"
    message.set_content(body)
    if attachment:
        message.add_attachment(attachment[1], maintype="application", subtype="pdf",
                               filename=attachment[0])
    return MailEnvelope(uid=7, uid_validity=3, mailbox_hash="a" * 64,
                        message_id="<m1@example.test>", subject=subject,
                        from_email=sender, raw=message.as_bytes())


class FakeDB:
    """DB giả: trả lời theo bảng tra, và ghi lại mọi câu SQL đã chạy."""

    def __init__(self, *, codes=("IT-0001",), position=None, existing=None,
                 settled=None):
        self.codes = list(codes)
        self.position = position
        self.existing = existing
        self.settled = settled
        self.statements: list[str] = []

    def execute(self, statement, params=None):
        sql = str(statement)
        self.statements.append(" ".join(sql.split())[:90])
        return _Result(self, sql, params or {})


class _Result:
    def __init__(self, db, sql, params):
        self.db, self.sql, self.params = db, sql, params

    def all(self):
        if "SELECT position_code FROM app_private.positions" in self.sql:
            return [(code,) for code in self.db.codes]
        return []

    def mappings(self):
        return self

    def first(self):
        if "FROM app_private.positions p" in self.sql:
            return self.db.position
        return None

    def scalar_one_or_none(self):
        if "FROM app_private.applications a" in self.sql:
            return self.db.existing
        if "FROM app_private.mail_intake_messages" in self.sql:
            return self.db.settled
        return None

    def scalar_one(self):
        return "receipt-1"


READY_POSITION = {
    "position_id": "11111111-1111-1111-1111-111111111111",
    "position_code": "IT-0001", "status": "OPEN",
    "deadline_ok": True, "has_approved_criteria": True,
}


# ------------------------------------------------------------ chặn sớm
def test_a_mail_without_a_position_code_goes_to_review(pull):
    """Không đoán vị trí. Hồ sơ sai vị trí đẩy ứng viên thật xuống bảng xếp hạng."""
    status, reason, _app, _code = pull.process_envelope(
        FakeDB(position=READY_POSITION), _envelope(subject="Nộp CV ạ"), "a" * 64,
        dry_run=True)
    assert status == "REVIEW"
    assert reason == "NO_POSITION_CODE"


def test_a_code_found_in_the_body_works_when_the_subject_has_none(pull, clean_scanner):
    status, _reason, _app, code = pull.process_envelope(
        FakeDB(position=READY_POSITION),
        _envelope(subject="Nộp CV", body="Em ứng tuyển vị trí IT-0001 ạ"),
        "a" * 64, dry_run=True)
    assert status == "ACCEPTED"
    assert code == "IT-0001"


def test_an_already_handled_mail_is_not_processed_again(pull):
    """Bấm lại cron không được tạo hồ sơ thứ hai cho cùng một lá thư."""
    db = FakeDB(settled="ACCEPTED")
    status, reason, _app, _code = pull.process_envelope(
        db, _envelope(), "a" * 64, dry_run=True)
    assert status == "ACCEPTED"
    assert reason == "ALREADY_HANDLED"


def test_a_closed_position_goes_to_review_with_a_named_reason(pull):
    closed = {**READY_POSITION, "status": "CLOSED"}
    status, reason, _app, code = pull.process_envelope(
        FakeDB(position=closed), _envelope(), "a" * 64, dry_run=True)
    assert status == "REVIEW"
    assert reason == "POSITION_CLOSED"
    assert code == "IT-0001", "vẫn ghi mã để HR biết thư nói về vị trí nào"


def test_the_same_person_applying_twice_is_a_duplicate_not_a_second_record(pull):
    """Hai dòng cho một người trong một vị trí làm hỏng bảng xếp hạng."""
    db = FakeDB(position=READY_POSITION, existing="app-old")
    status, reason, app, _code = pull.process_envelope(db, _envelope(), "a" * 64,
                                                       dry_run=True)
    assert status == "DUPLICATE"
    assert app == "app-old"


def test_a_mail_without_a_cv_attachment_goes_to_review(pull):
    status, reason, _app, _code = pull.process_envelope(
        FakeDB(position=READY_POSITION), _envelope(attachment=None), "a" * 64,
        dry_run=True)
    assert status == "REVIEW"
    assert reason == "NO_ATTACHMENT"


# ------------------------------------------------------------ ghi thật
def test_dry_run_never_writes_the_application(pull, monkeypatch, clean_scanner):
    """Mặc định là chạy thử. Không có `--confirm-live` thì không được tạo hồ sơ."""
    calls = []
    monkeypatch.setattr(pull, "_commit_intake", lambda *a, **k: calls.append(k))

    db = FakeDB(position=READY_POSITION)
    status, reason, app, _code = pull.process_envelope(db, _envelope(), "a" * 64,
                                                       dry_run=True)
    assert status == "ACCEPTED"
    assert reason == "DRY_RUN"
    assert app is None
    assert calls == [], "chạy thử mà ghi vào DB là hỏng đúng thứ nó bảo vệ"


def test_live_run_commits_with_source_email_not_email_test(pull, monkeypatch, clean_scanner):
    """Nguồn phải là EMAIL. Dùng EMAIL_TEST sẽ trộn hồ sơ thật với dữ liệu thử.

    Hồ sơ EMAIL_TEST có tên/email ghi đè bằng hằng số và không có consent; một
    script dọn dữ liệu test sẽ xoá nhầm CV thật.
    """
    seen = {}
    monkeypatch.setattr(pull, "document_processor",
                        type("P", (), {"validate_file": staticmethod(
                            lambda *a, **k: _async_return("application/pdf"))}))

    def fake_commit(*args, **kwargs):
        seen["source"] = kwargs.get("source")
        seen["email"] = args[5]
        seen["name"] = args[4]

    monkeypatch.setattr(pull, "_commit_intake", fake_commit)

    db = FakeDB(position=READY_POSITION)
    status, _reason, _app, _code = pull.process_envelope(db, _envelope(), "a" * 64,
                                                         dry_run=False)
    # Không có application trả về vì FakeDB không mô phỏng receipt COMMITTED.
    assert status in {"FAILED", "ACCEPTED"}
    assert seen.get("source") == "EMAIL"
    assert seen.get("email") == "candidate@example.test"


def _async_return(value):
    async def _inner(*_a, **_k):
        return value
    return _inner()


def test_a_mail_goes_to_review_when_the_scanner_is_unavailable(pull, monkeypatch):
    """CLAMAV_UNIX_SOCKET rỗng hoặc clamd chết → REVIEW, không nhập.

    CV là tệp do người lạ gửi. Không quét được thì để HR tải tay: chậm một chút,
    nhưng không đưa tệp chưa kiểm vào hệ thống. Đây là hành vi mặc định, và test
    này khẳng định nó không bị nới khi thêm tính năng.
    """
    from app.services.malware_scan import ScanVerdict
    monkeypatch.setattr(pull, "scan_bytes", lambda *a, **k: ScanVerdict.UNAVAILABLE)
    status, reason, _app, _code = pull.process_envelope(
        FakeDB(position=READY_POSITION), _envelope(), "a" * 64, dry_run=True)
    assert status == "REVIEW"
    assert reason == "ANTIVIRUS_UNAVAILABLE"


def test_an_infected_attachment_is_never_accepted(pull, monkeypatch):
    from app.services.malware_scan import ScanVerdict
    monkeypatch.setattr(pull, "scan_bytes", lambda *a, **k: ScanVerdict.INFECTED)
    status, reason, _app, _code = pull.process_envelope(
        FakeDB(position=READY_POSITION), _envelope(), "a" * 64, dry_run=True)
    assert status == "REVIEW"
    assert reason == "MALWARE"
