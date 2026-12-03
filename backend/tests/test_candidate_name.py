import pytest

from app.services.intake.candidate_name import guess_candidate_name


@pytest.mark.parametrize(
    "text,expected",
    [
        (
            "Lam Quoc Viet\nSenior Data Engineer Hanoi, Vietnam | +84 90 000 2084 | viet.lam@example.com\nSUMMARY",
            "Lam Quoc Viet",
        ),
        ("--- Page 1 ---\nNGUYỄN VĂN AN\nBackend Developer\nan@x.vn", "Nguyễn Văn An"),
        ("--- Page 1 ---\nTrần Thị Bích Ngọc\nHà Nội", "Trần Thị Bích Ngọc"),
        ("CURRICULUM VITAE\nPhạm Đức Anh\n+84 912 345 678", "Phạm Đức Anh"),
        ("Senior Data Engineer\nHanoi, Vietnam\nTang Gia Han\nEmail: han@example.com", "Tang Gia Han"),
        # The name part of a line shared with a job title or a phone number.
        ("Le Hoang Phuc | DevSecOps Engineer", "Le Hoang Phuc"),
        ("Phạm Minh Đức - Data Engineer\nHà Nội", "Phạm Minh Đức"),
        ("Trần Văn Hùng | 0912 345 678", "Trần Văn Hùng"),
        # "Hồ" is a family name, not only the start of "Hồ sơ" / "Hồ Chí Minh".
        ("HỒ NGỌC SƠN\nBackend Developer", "Hồ Ngọc Sơn"),
        ("HỒ SƠ ỨNG VIÊN\nHồ Thanh Phong\nKỹ sư phần mềm", "Hồ Thanh Phong"),
        # Only under the signature at the end of the CV.
        ("Backend Developer\nKinh nghiệm\nTôi xin cam đoan.\nNgười khai\nĐinh Thảo Vy", "Đinh Thảo Vy"),
    ],
)
def test_name_from_the_top_of_a_cv(text, expected):
    assert guess_candidate_name(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "Senior Data Engineer",
        "viet.lam@example.com",
        "SUMMARY OF QUALIFICATIONS",
        "Ho Chi Minh City",
        "",
        None,
        "Curriculum Vitae",
        "1 2 3 4",
        "a b",
        # Headings, job titles and places that look like capitalised names.
        "Kinh Nghiệm Làm Việc\nCông ty ABC",
        "Dental Hygienist\nPatient care",
        "Key Achievements",
        "Areas Of Competence",
        "Thành Phố Hồ Chí Minh",
        "Hà Nội\nViệt Nam",
        "Học Vấn\nĐại Học Bách Khoa",
    ],
)
def test_unsure_means_no_name(text):
    assert guess_candidate_name(text) is None
