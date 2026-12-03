"""The candidate's name must not survive redaction, wherever the CV puts it.

redact_text(..., detect_first_line_name=True) is what the CV text goes through
before it is stored and sent to the model. A leak here sends a person's name to
the AI provider. The other way round, professional content (skills, companies,
schools, projects) must stay readable or the CV cannot be scored.
"""

import unicodedata

import pytest

from app.services.intake.candidate_name import fold, guess_candidate_name
from app.services.intake.redaction import REDACTED, redact_text

NAMES = [
    "Trần Văn Hùng",
    "Nguyễn Thị Lan",
    "Hồ Ngọc Sơn",
    "Hồ Thanh Phong",
    "Đỗ Đức Anh",
    "Lý Quốc Huy",
    "Dương Khánh Linh",
    "Huỳnh Văn Tài",
    "Mai Anh Tuấn",
    "Hà Thu Trang",
    "Tạ Minh Nhật",
    "Đinh Thảo Vy",
    "Nguyễn Thị Bích Ngọc",
    "Tôn Nữ Thị Minh Châu",
    "Lê Na",
]
BODY = (
    "Backend Developer\n0912 345 678 | an.example@example.test\nSummary\n"
    "Python developer with 4 years of experience.\nExperience\nPython Developer, ABC Tech (2021 - nay)\n"
    "- Built REST APIs with FastAPI and PostgreSQL\nEducation\nKỹ sư CNTT, Đại học Bách Khoa Hà Nội, 2020\n"
)
LAYOUTS = {
    "alone on the first line": lambda n: f"{n}\n{BODY}",
    "upper case first line": lambda n: f"{n.upper()}\n{BODY}",
    "first line without accents": lambda n: f"{fold(n).title()}\n{BODY}",
    "after a CURRICULUM VITAE heading": lambda n: f"CURRICULUM VITAE\n{n}\n{BODY}",
    "after a HỒ SƠ ỨNG VIÊN heading": lambda n: f"HỒ SƠ ỨNG VIÊN\n{n}\n{BODY}",
    "with a 'Họ và tên:' label": lambda n: f"THÔNG TIN CÁ NHÂN\nHọ và tên: {n}\n{BODY}",
    "with a 'Tên:' label": lambda n: f"Tên: {n}\n{BODY}",
    "with a 'Họ tên ứng viên:' label": lambda n: f"Họ tên ứng viên: {n}\n{BODY}",
    "label and value in a table": lambda n: f"Họ và tên\t{n}\nNgày sinh\t01/01/2000\n{BODY}",
    "on the job title line": lambda n: f"{n} - Backend Developer\n{BODY}",
    "on the phone line": lambda n: f"{n} | 0912 345 678\n{BODY}",
    "next to an email": lambda n: f"{n} hung.example@example.test\n{BODY}",
    "with a nickname in parentheses": lambda n: f"{n} (Hugo)\n{BODY}",
    "with OCR noise around it": lambda n: f"~ {n} ~\n{BODY}",
    "with a Mr. prefix": lambda n: f"Mr. {n}\n{BODY}",
    "on line 3 after title and city": lambda n: f"Backend Developer\nHà Nội\n{n}\n{BODY}",
    "after a contact block": lambda n: f"0912 345 678\nan.example@example.test\nHà Nội\n{n}\n{BODY}",
    "only under the signature": lambda n: f"{BODY}Tôi xin cam đoan thông tin trên là đúng.\nNgười khai\n{n}\n",
    "only under 'Trân trọng,'": lambda n: f"{BODY}Trân trọng,\n{n}\n",
    "repeated in the introduction": lambda n: f"{n}\n{BODY}Giới thiệu: Tôi là {n.upper()} ({fold(n).title()}).\n",
    "repeated in a page 2 header": lambda n: f"{n}\n{BODY}--- Page 2 ---\n{n} - CV trang 2\nDự án\n",
    "decomposed (NFD) text": lambda n: unicodedata.normalize("NFD", f"{n}\n{BODY}Tôi là {n}.\n"),
}


def _leaks(name: str, redacted: str) -> bool:
    text = " ".join(fold(redacted).replace("|", " ").replace(".", " ").replace("(", " ").split())
    return " " + " ".join(fold(name).split()) + " " in " " + text + " "


@pytest.mark.parametrize("layout", LAYOUTS)
@pytest.mark.parametrize("name", NAMES)
def test_name_is_masked_wherever_the_cv_puts_it(layout, name):
    redacted = redact_text(LAYOUTS[layout](name), detect_first_line_name=True)
    assert not _leaks(name, redacted), redacted
    assert REDACTED in redacted


@pytest.mark.parametrize(
    "text,name",
    [
        ("John Michael Smith\nSoftware Engineer\n", "John Michael Smith"),
        ("CURRICULUM VITAE\nMaria Garcia\nData Analyst\n", "Maria Garcia"),
        ("Data Analyst\nMaria Garcia\nSkills\nSQL\n", "Maria Garcia"),
        ("Hung Tran Van\nBackend Developer\n", "Hung Tran Van"),
        ("Full Name: Pham Gia Bao\nBackend Developer\n", "Pham Gia Bao"),
        ("Backend Developer\nExperience\nABC Tech\nSincerely,\nTran Van Hung\n", "Tran Van Hung"),
    ],
)
def test_foreign_and_western_order_names_are_masked(text, name):
    redacted = redact_text(text, detect_first_line_name=True)
    assert not _leaks(name, redacted), redacted


@pytest.mark.parametrize(
    "text,kept",
    [
        ("Trần Văn Hùng\nKỹ năng\nLý Thuyết Đồ Thị\nPython\n", ["Lý Thuyết Đồ Thị"]),
        ("Trần Văn Hùng\nCông ty ABC, 12 Lê Lợi\nPython\n", ["Lê Lợi"]),
        ("Trần Văn Hùng\nKinh nghiệm\nMai Linh Group\nVũ Hoàng Logistics\n", ["Mai Linh Group", "Vũ Hoàng Logistics"]),
        (
            "Trần Văn Hùng\nHọc vấn\nĐại Học Bách Khoa Hà Nội\nĐại học Tôn Đức Thắng\n",
            ["Đại Học Bách Khoa Hà Nội", "Tôn Đức Thắng"],
        ),
        (
            "Trần Văn Hùng\nPython, Java, SQL\nReact Native\nMachine Learning\n",
            ["Python, Java, SQL", "React Native", "Machine Learning"],
        ),
        (
            "Trần Văn Hùng\nDự án\nLê Lab Platform\nHồ Sơ Bệnh Án Điện Tử\n",
            ["Lê Lab Platform", "Hồ Sơ Bệnh Án Điện Tử"],
        ),
        ("Trần Văn Hùng\nHồ Chí Minh City\nTP. Hồ Chí Minh\n", ["Hồ Chí Minh City", "TP. Hồ Chí Minh"]),
        (
            "Trần Văn Hùng\nKinh nghiệm\nXác nhận yêu cầu khách hàng\nMachine Learning\nDeep Learning\n",
            ["Machine Learning", "Deep Learning"],
        ),
    ],
)
def test_professional_content_is_not_masked(text, kept):
    redacted = redact_text(text, detect_first_line_name=True)
    for phrase in kept:
        assert phrase in redacted, redacted


def test_professional_content_survives_next_to_the_name():
    redacted = redact_text(LAYOUTS["on the job title line"]("Hồ Ngọc Sơn"), detect_first_line_name=True)
    for kept in (
        "Backend Developer",
        "Python developer with 4 years",
        "FastAPI and PostgreSQL",
        "Đại học Bách Khoa Hà Nội",
        "2021 - nay",
        "Summary",
        "Education",
    ):
        assert kept in redacted


def test_a_heading_is_not_mistaken_for_a_name():
    text = "Kinh Nghiệm Làm Việc\nCông ty ABC (2020 - 2023)\nKỹ Năng\nPython, SQL\n"
    assert redact_text(text, detect_first_line_name=True) == text


def test_redaction_is_idempotent():
    once = redact_text(LAYOUTS["after a CURRICULUM VITAE heading"]("Hồ Văn Phúc"), detect_first_line_name=True)
    assert redact_text(once, detect_first_line_name=True) == once


@pytest.mark.parametrize(
    "layout",
    [
        "with a 'Tên:' label",
        "with a 'Họ tên ứng viên:' label",
        "next to an email",
        "with a nickname in parentheses",
        "with OCR noise around it",
        "on line 3 after title and city",
        "only under 'Trân trọng,'",
    ],
)
def test_the_displayed_name_is_the_person(layout):
    assert guess_candidate_name(LAYOUTS[layout]("Hồ Thanh Phong")) == "Hồ Thanh Phong"


# Known limits of a rule-based finder; kept here so a fix shows up as XPASS.
@pytest.mark.xfail(strict=True, reason="letters spaced out one by one are not read as words")
def test_spaced_out_capitals():
    redacted = redact_text("T R Ầ N  V Ă N  H Ù N G\nBackend Developer\n", detect_first_line_name=True)
    assert "T R Ầ N" not in redacted


@pytest.mark.xfail(strict=True, reason="only the top 12 lines and the signature are searched")
def test_name_far_below_the_top():
    text = "\n".join(f"Dòng {i}" for i in range(14)) + "\nTrần Văn Hùng\n"
    assert not _leaks("Trần Văn Hùng", redact_text(text, detect_first_line_name=True))
