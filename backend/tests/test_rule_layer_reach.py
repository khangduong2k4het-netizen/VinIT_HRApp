"""Lớp luật phải quyết định được phần lớn tiêu chí, không phải 0/7.

Đo trên production 2026-12-01, hồ sơ Andrei Popescu, cả ba lần chấm:

    so_rule = 0    so_llm = 7

Bảy trên bảy tiêu chí đều do model quyết định, dù repo có sẵn engine luật với
alias thuật ngữ, chunking và khớp không dấu. Hệ quả: mọi hồ sơ đều phụ thuộc
model, và mọi lần model đổi ý đều thành một lần điểm đổi.

Ba nguyên nhân, ba nhóm test dưới đây.
"""
from __future__ import annotations

import pytest

from app.services.deterministic_matching import (
    DeterministicMatchingEngine,
    deterministic_matcher,
)


def _criteria(*names):
    return [{"criterion_id": f"c{index}", "name": name, "description": "",
             "requirement_level": "MUST", "weight": 1, "group": "G"}
            for index, name in enumerate(names)]


# ---------------------------------------------------------------------------
# (a) Tên tiêu chí dùng "+" làm dấu phân cách
#
# Ba trong bốn tiêu chí MUST trong production viết bằng "+":
# `Testing+Collaboration`, `REST+Python Web Fw`, `SQL+Relational DB`.
# Bộ tách chỉ hiểu "and|or|&", nên "+" biến cả cụm thành MỘT khái niệm không bao
# giờ khớp — và cùng một tiêu chí cho hai kết quả khác hẳn nhau tuỳ dấu HR gõ.
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("name,expected", [
    ("Testing+Collaboration", ["testing", "collaboration"]),
    ("REST+Python Web Fw", ["rest", "python web fw"]),
    ("SQL+Relational DB", ["sql", "relational db"]),
    # Viết bằng "and" phải cho CÙNG kết quả — đó là cả điểm của bản sửa này.
    ("Testing and Collaboration", ["testing", "collaboration"]),
])
def test_plus_separator_splits_like_the_word_and(name, expected):
    assert DeterministicMatchingEngine._criterion_name_concepts(name) == expected


def test_ci_cd_survives_the_plus_fix():
    """"+" được cắt, "/" thì KHÔNG: CI/CD là một thuật ngữ, không phải phép chia."""
    assert DeterministicMatchingEngine._criterion_name_concepts("CI/CD Pipelines") == [
        "ci cd pipelines"]


# ---------------------------------------------------------------------------
# (b) Tiêu chí ghép: hai vế, hai chỗ trong CV
# ---------------------------------------------------------------------------
CV_BOTH_HALVES = """A
WORK EXPERIENCE
- Wrote pytest suites with 85% coverage.
- Mentored two juniors and coordinated with product teams weekly.
"""

CV_ONE_HALF = """A
WORK EXPERIENCE
- Wrote pytest suites with 85% coverage.
"""

CV_NEITHER = """TRAN THI BINH
Ke toan tong hop
KY NANG
Excel, bao cao thue.
"""


def test_a_compound_criterion_is_decided_when_both_halves_appear():
    result = deterministic_matcher.evaluate_criteria(
        CV_BOTH_HALVES, _criteria("Testing+Collaboration"), None)
    assert len(result["findings"]) == 1
    assert result["findings"][0]["outcome"] in {"MATCH", "STRONG_MATCH"}


def test_one_half_of_a_compound_criterion_is_not_a_pass():
    """Đây là ca đã lọt qua ngưỡng cũ.

    Tách "Testing+Collaboration" thành hai khái niệm, CV chỉ có "pytest suites"
    -> coverage 0.5, đúng bằng ngưỡng `>= 0.5`, nên tiêu chí thành MATCH dù CV
    không hề nói gì về làm việc nhóm. Một nửa yêu cầu bị chấm thành đáp ứng đủ.
    """
    result = deterministic_matcher.evaluate_criteria(
        CV_ONE_HALF, _criteria("Testing+Collaboration"), None)
    assert result["findings"] == []
    assert result["unresolved_criterion_ids"] == ["c0"]


def test_no_evidence_at_all_is_still_unresolved_not_matched():
    result = deterministic_matcher.evaluate_criteria(
        CV_NEITHER, _criteria("Testing+Collaboration"), None)
    assert result["findings"] == []


def test_two_ways_of_saying_one_thing_is_still_one_requirement():
    """"SQL and Relational Databases" là MỘT yêu cầu, không phải hai.

    Đòi cả hai vế sẽ biến tiêu chí dễ viết nhất của HR thành tiêu chí không bao
    giờ khớp bằng luật — đúng lỗi mà bản sửa này sinh ra để tránh.
    """
    cv = "A\nWORK EXPERIENCE\n- Designed relational schemas and tuned slow SQL queries.\n"
    result = deterministic_matcher.evaluate_criteria(
        cv, _criteria("SQL and Relational Databases"), None)
    assert len(result["findings"]) == 1


@pytest.mark.parametrize("cv", [
    "A\nWORK EXPERIENCE\n- Led a team of 5 engineers on backend migration.\n",
    "A\nWORK EXPERIENCE\n- Worked with Kubernetes clusters.\n",
])
def test_generic_team_words_do_not_count_as_collaboration(cv):
    """"team of 5" và "worked with X" không phải bằng chứng về làm việc nhóm.

    Nếu "team" được nhận là collaboration thì mọi CV đều đạt tiêu chí này, và
    luật trở thành một cái máy nói "đạt" — tệ hơn không có luật, vì người đọc
    không còn cách nào biết nó đã khớp cái gì.
    """
    result = deterministic_matcher.evaluate_criteria(
        cv, _criteria("Testing+Collaboration"), None)
    assert result["findings"] == []


# ---------------------------------------------------------------------------
# (c) Luật âm: lớp luật phải nói được "trượt", không chỉ "đạt"
#
# Toàn bộ phần còn lại của module chỉ có thể cứu ứng viên hoặc im lặng. Một hệ
# thống chỉ biết cứu thì mọi hồ sơ trượt đều phải đi qua model — kể cả hồ sơ mà
# CV đã nói thẳng "chưa từng dùng Docker".
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("cv", [
    "A\nWORK EXPERIENCE\n- No experience with Docker.\n",
    "A\nKINH NGHIEM\n- Chua tung dung Docker trong cong viec.\n",
    "A\nWORK EXPERIENCE\n- Not familiar with Docker.\n",
])
def test_the_cv_stating_it_lacks_a_skill_is_a_rule_no_match(cv):
    result = deterministic_matcher.evaluate_criteria(cv, _criteria("Docker"), None)
    assert len(result["findings"]) == 1
    finding = result["findings"][0]
    assert finding["outcome"] == "NO_MATCH"
    assert finding["decision_source"] == "RULE"


def test_not_only_is_affirmation_not_negation():
    """"Not only Docker but also Kubernetes" là lời khen, không phải lời loại."""
    cv = "A\nWORK EXPERIENCE\n- Not only Docker but also Kubernetes.\n"
    result = deterministic_matcher.evaluate_criteria(cv, _criteria("Docker"), None)
    assert [f["outcome"] for f in result["findings"]] != ["NO_MATCH"]


def test_silence_is_not_negation():
    """Không nhắc tới thì KHÔNG phải trượt bằng luật — đó là việc của luật vắng
    mặt (`absence_check`), nơi có đối chiếu toàn văn CV."""
    cv = "A\nWORK EXPERIENCE\n- Built APIs.\n"
    result = deterministic_matcher.evaluate_criteria(cv, _criteria("Docker"), None)
    assert result["findings"] == []
    assert result["unresolved_criterion_ids"] == ["c0"]


def test_a_negation_outside_work_evidence_is_not_decisive():
    """Tự phủ định trong phần "mục tiêu nghề nghiệp" không nói gì về kinh nghiệm."""
    cv = "A\nSUMMARY\n- Looking to move away from Docker work.\n"
    result = deterministic_matcher.evaluate_criteria(cv, _criteria("Docker"), None)
    assert result["findings"] == []


# ---------------------------------------------------------------------------
# (d) `requirement_spec` do AI sinh không được mở rộng umbrella
#
# Đây là nguyên nhân THẬT của so_rule=0, tìm ra bằng cách chạy engine trên đúng
# dữ liệu production (hồ sơ 80615386, Java developer chuyển sang Python).
#
# `_add_concept_group` có mở rộng "sản phẩm cụ thể chứng minh khái niệm rộng",
# nhưng nó chỉ được gọi cho spec TỰ SINH từ tên tiêu chí. Spec do AI sinh và lưu
# trong `criteria_items.requirement_spec` đi qua `_add_term` — nơi trước bản sửa
# này không hề mở rộng.
#
# Hệ quả đo được: tiêu chí "SQL" với terms ["SQL", "PostgreSQL", ...], CV ghi
# MySQL. " sql " không phải chuỗi con của " mysql ", nên từ khoá "SQL" KHÔNG BAO
# GIỜ khớp — coverage dừng ở 0.40, dưới ngưỡng 0.50, cả 7 tiêu chí rơi sang LLM.
# ---------------------------------------------------------------------------
_JAVA_CV = """Andrei Popescu
WORK EXPERIENCE
- Developed Java APIs for the credit product catalogue.
- Wrote JUnit tests for the business layer, raising coverage from 30% to 78%.
- Designed relational database schemas in MySQL, tuned slow queries.
- Performed code reviews for two junior developers.
SKILLS
Java, Spring Boot, MySQL, REST, JUnit, Git, Maven
"""

_STORED_SPECS = [
    ("SQL and Relational Database Experience",
     ["SQL", "PostgreSQL", "database", "transaction", "relational"]),
    ("Testing and Team Collaboration",
     ["unit test", "integration test", "pytest", "code review", "collaboration"]),
]


def _stored_spec_criteria():
    return [{"criterion_id": f"c{index}", "name": name, "category": "MUST_HAVE",
             "weight_in_group": 1, "display_order": index,
             "requirement_spec": {"kind": "SKILL", "terms": terms}}
            for index, (name, terms) in enumerate(_STORED_SPECS)]


def test_a_stored_spec_expands_product_names_to_their_family():
    """CV ghi MySQL phải chứng minh được tiêu chí "SQL".

    Đây là ca đã làm cả 7 tiêu chí rơi sang LLM trên production.
    """
    result = deterministic_matcher.evaluate_criteria(_JAVA_CV, _stored_spec_criteria(), None)
    sql_finding = next((f for f in result["findings"] if f["criterion_id"] == "c0"), None)
    assert sql_finding is not None, "tiêu chí SQL phải được luật quyết định"
    assert sql_finding["outcome"] in {"MATCH", "STRONG_MATCH"}


def test_junit_proves_a_unit_test_criterion():
    """CV ghi JUnit, spec ghi "unit test" — cùng một thứ, khác cách viết."""
    result = deterministic_matcher.evaluate_criteria(_JAVA_CV, _stored_spec_criteria(), None)
    testing = next((f for f in result["findings"] if f["criterion_id"] == "c1"), None)
    assert testing is not None, "tiêu chí Testing phải được luật quyết định"


def test_the_family_expansion_only_goes_one_way():
    """MySQL chứng minh SQL, nhưng KHÔNG chứng minh PostgreSQL.

    Mở rộng hai chiều sẽ khiến tiêu chí "Kinh nghiệm PostgreSQL" được đáp ứng
    bởi một CV chỉ có MySQL — sai về nghiệp vụ và không có gì phát hiện.
    """
    cv = "A\nWORK EXPERIENCE\n- Designed relational schemas in MySQL.\n"
    pg = [{"criterion_id": "c0", "name": "PostgreSQL", "category": "MUST_HAVE",
           "weight_in_group": 1, "display_order": 1,
           "requirement_spec": {"kind": "SKILL", "terms": ["PostgreSQL"]}}]
    result = deterministic_matcher.evaluate_criteria(cv, pg, None)
    assert [f["outcome"] for f in result["findings"]] != ["MATCH", "STRONG_MATCH"]


def test_a_candidate_who_lacks_python_is_still_not_matched():
    """"Looking to move towards Python" là CHƯA có Python, không phải có.

    Đây là ca mà việc luật không quyết định là ĐÚNG: hồ sơ thật là Java
    developer đang chuyển sang. Mở rộng từ khoá không được biến nó thành đạt.
    """
    python = [{"criterion_id": "c0", "name": "Python Application Development Experience",
               "category": "MUST_HAVE", "weight_in_group": 1, "display_order": 1,
               "requirement_spec": {"kind": "SKILL",
                                    "terms": ["Python", "application", "backend",
                                              "development", "scripting"]}}]
    cv = ("A\nSUMMARY\nExperienced Java backend developer looking to move towards Python.\n")
    result = deterministic_matcher.evaluate_criteria(cv, python, None)
    assert result["findings"] == []
