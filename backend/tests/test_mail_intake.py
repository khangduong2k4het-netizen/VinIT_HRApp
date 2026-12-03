"""Luật nhận diện email ứng tuyển — phần quyết định hồ sơ vào vị trí nào.

Mỗi test ở đây tương ứng với một cách thư thật làm hỏng luồng. Chúng không cần
hộp thư, không cần mạng: đó là lý do toàn bộ luật nằm trong hàm thuần.
"""
from app.services.mail_intake import (
    find_position_codes,
    fingerprint_source,
    pick_position,
    position_readiness,
)

KNOWN = {"IT-0001", "IT-0002", "HR-0001"}


# --------------------------------------------------------------- tìm mã
def test_finds_a_code_anywhere_in_the_subject():
    assert find_position_codes("Ứng tuyển vị trí IT-0001") == ["IT-0001"]
    assert find_position_codes("IT-0001") == ["IT-0001"]
    assert find_position_codes("[HRA] CV - HR-0001 - Nguyễn Văn A") == ["HR-0001"]


def test_code_is_case_insensitive_because_candidates_type_it_by_hand():
    """Ứng viên gõ tay. `it-0001` phải khớp `IT-0001` trong DB."""
    assert find_position_codes("nộp cho it-0001") == ["IT-0001"]
    assert find_position_codes("It-0002") == ["IT-0002"]


def test_does_not_match_lookalikes_when_the_real_codes_are_known():
    """"COVID-19", "ISO-9001" trông giống mã nhưng không phải mã của hệ thống.

    Lọc bằng DB chứ không bằng hình dạng chuỗi: một danh sách đen từ ngữ không
    bao giờ đủ ("COVID-19", "ISO-9001", "Windows-10", "Level-3", ...).
    """
    text = "nghỉ vì COVID-19, chứng chỉ ISO-9001, dùng Windows-10"
    assert find_position_codes(text, KNOWN) == []
    # Không truyền known_codes thì đây là chẩn đoán: thấy mọi thứ trông giống mã.
    assert "COVID-19" in find_position_codes(text)


def test_a_single_letter_prefix_is_never_a_code():
    """Mã do hệ thống sinh có tiền tố tối thiểu 2 ký tự."""
    assert find_position_codes("X-0001") == []
    assert find_position_codes("X-0001", KNOWN) == []


def test_returns_each_code_once_in_order_of_appearance():
    assert find_position_codes("IT-0002 rồi IT-0001 rồi IT-0002") == ["IT-0002", "IT-0001"]


# ------------------------------------------------------- chọn vị trí
def test_subject_wins_over_body():
    """Tiêu đề là chỗ người gửi cố ý khai báo; thân thư hay nhắc vị trí khác."""
    code, reason = pick_position("Ứng tuyển IT-0001", "Tôi cũng thấy tin HR-0001", KNOWN)
    assert code == "IT-0001"
    assert reason == ""


def test_body_is_used_when_subject_has_no_code():
    code, reason = pick_position("Nộp CV", "Em muốn ứng tuyển IT-0002 ạ", KNOWN)
    assert code == "IT-0002"
    assert reason == ""


def test_no_code_anywhere_is_a_named_reason_not_a_guess():
    code, reason = pick_position("Nộp CV", "Kính gửi phòng nhân sự", KNOWN)
    assert code is None
    assert reason == "NO_POSITION_CODE"


def test_two_different_positions_in_one_mail_is_not_resolved_by_guessing():
    """Chọn một trong hai là đoán.

    Đoán sai thì hồ sơ nằm ở danh sách xếp hạng của vị trí khác và đẩy một ứng
    viên thật xuống — sai lầm không ai phát hiện được về sau.
    """
    code, reason = pick_position("Ứng tuyển IT-0001 hoặc IT-0002", "", KNOWN)
    assert code is None
    assert reason == "AMBIGUOUS_CODE_SUBJECT"


def test_a_code_that_is_not_in_the_system_says_so():
    """Khác với "không gõ mã": người gửi đã khai báo, chỉ là sai mã."""
    code, reason = pick_position("Ứng tuyển ZZ-9999", "", KNOWN)
    assert code is None
    assert reason == "UNKNOWN_CODE_SUBJECT"


def test_the_same_code_twice_is_not_ambiguous():
    """Nhắc lại cùng một vị trí nhiều lần vẫn là một vị trí."""
    code, reason = pick_position("IT-0001", "IT-0001 ạ, em nộp IT-0001", KNOWN)
    assert code == "IT-0001"
    assert reason == ""


def test_does_not_read_the_whole_quoted_thread():
    """Mã nằm sâu trong phần trích dẫn thư cũ không phải tuyên bố của hôm nay."""
    body = ("Kính gửi anh chị, em nộp CV ạ.\n" + ("x" * 5000)
            + "\n----- Thư cũ -----\n> IT-0002")
    code, reason = pick_position("Nộp CV", body, KNOWN)
    assert code is None
    assert reason == "NO_POSITION_CODE"


# ------------------------------------------------- vị trí có nhận không
def test_open_position_with_approved_criteria_is_ready():
    ok, reason = position_readiness({
        "status": "OPEN", "deadline_ok": True, "has_approved_criteria": True,
    })
    assert ok is True and reason == ""


def test_closed_position_is_refused_with_a_reason():
    ok, reason = position_readiness({"status": "CLOSED", "deadline_ok": True,
                                     "has_approved_criteria": True})
    assert ok is False
    assert reason == "POSITION_CLOSED"


def test_position_past_its_deadline_is_refused():
    """Hạn đã qua thì `_commit_intake` trả 404 — phải chặn từ đây, không để lỗi."""
    ok, reason = position_readiness({"status": "OPEN", "deadline_ok": False,
                                     "has_approved_criteria": True})
    assert ok is False
    assert reason == "POSITION_DEADLINE_PASSED"


def test_position_without_approved_rubric_is_refused():
    """Chưa duyệt rubric thì chấm điểm sẽ 409 ở bước sau."""
    ok, reason = position_readiness({"status": "OPEN", "deadline_ok": True,
                                     "has_approved_criteria": False})
    assert ok is False
    assert reason == "POSITION_NOT_READY"


def test_missing_position_is_its_own_reason():
    ok, reason = position_readiness(None)
    assert ok is False
    assert reason == "POSITION_NOT_FOUND"


# ------------------------------------------------------------ khoá dedupe
def test_fingerprint_includes_uidvalidity_because_uids_get_reused():
    """Máy chủ IMAP đánh lại số thứ tự khi di trú hộp thư.

    UID 12 hôm qua và UID 12 hôm nay là hai lá thư khác nhau. Bỏ UIDVALIDITY
    thì hoặc nhập trùng, hoặc bỏ sót — cả hai đều im lặng.
    """
    a = fingerprint_source("a" * 64, 1, 12)
    b = fingerprint_source("a" * 64, 2, 12)
    assert a != b, "cùng UID khác UIDVALIDITY phải là hai lá thư khác nhau"


def test_fingerprint_is_stable_for_the_same_message():
    assert fingerprint_source("a" * 64, 7, 42) == fingerprint_source("a" * 64, 7, 42)
