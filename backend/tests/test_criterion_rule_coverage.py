"""Bộ tiêu chí có mô tả, và rule chấm được những gì nó thực sự hiểu.

Ba bản sửa được kiểm ở đây:

B1 — `description` của tiêu chí phải tới mô hình. Trước đây nó bị bỏ khỏi
     payload, nên mô hình chỉ nhận một cụm danh từ ghép và không biết cần tìm gì.

B2 — không nằm ở tệp này (xem `test_hr_verdict_scoring.py`).

B3 — tiêu chí do rule kết luận không được hạ cấp bởi bước kiểm chứng trích dẫn,
     nếu trích dẫn thật sự nằm trong CV. Rule tự chọn câu trích từ chính CV nên
     về nguyên tắc luôn khớp; test này canh chừng để một thay đổi sau này không
     âm thầm phá điều đó.

Phần lớn còn lại kiểm chuyện lớn hơn cả ba: **máy phải đọc được tên tiêu chí
như người viết CV đọc nó**. Nguyên nhân của "5/7 Chưa rõ" không phải CV thiếu
bằng chứng, mà là rule đi tìm nguyên cụm "REST API Development" trong một CV
ghi "Designed REST APIs".
"""
from pathlib import Path

from app.services.deterministic_matching import (
    DeterministicMatchingEngine,
    _concept_variants,
)
from app.services.llm_client import LLMClient
from app.services.matching import matching_engine

CV = """NGUYEN VAN AN
Backend Engineer

EXPERIENCE
- 5 years developing payment systems in Python with Django and Flask.
- Designed REST APIs serving 2 million requests per day.
- Worked with PostgreSQL and Redis for data storage and caching.
- Wrote automated tests with pytest, achieving 85% coverage.
- Containerised services with Docker and deployed through Jenkins CI pipelines.

SKILLS
Python, Django, Flask, PostgreSQL, Redis, Docker, Jenkins, pytest, Git

EDUCATION
Bachelor of Computer Science, Hanoi University of Science and Technology
"""

CRITERIA = [
    {"criterion_id": f"c{i}", "name": name, "category": category,
     "weight_in_group": weight, "display_order": i + 1}
    for i, (name, category, weight) in enumerate([
        ("Python Application Development", "MUST_HAVE", 25),
        ("REST API Development", "MUST_HAVE", 25),
        ("SQL and Relational Databases", "MUST_HAVE", 20),
        ("Automated Testing", "MUST_HAVE", 15),
        ("Docker Containerisation", "NICE_TO_HAVE", 10),
        ("CI/CD Pipelines", "NICE_TO_HAVE", 5),
    ])
]


def _engine():
    return DeterministicMatchingEngine()


def test_a_well_written_cv_is_fully_decided_by_rules():
    """Toàn bộ mục đích của những bản sửa này: HR không phải xử lý ca này."""
    result = _engine().evaluate_criteria(CV, CRITERIA, None)
    assert result["unresolved_criterion_ids"] == []
    assert len(result["findings"]) == len(CRITERIA)
    for finding in result["findings"]:
        assert finding["outcome"] in {"MATCH", "STRONG_MATCH"}
        assert finding["decision_source"] == "RULE"


def test_every_rule_quote_is_verifiable_against_the_cv():
    """B3: rule tự chọn câu từ CV nên không có lý do gì trích dẫn lại trượt."""
    result = _engine().evaluate_criteria(CV, CRITERIA, None)
    for finding in result["findings"]:
        quote = (finding.get("evidence") or {}).get("verbatim_quote") or ""
        assert quote, finding["criterion_id"]
        assert matching_engine.find_quote_span(quote, CV) is not None, (
            f"rule quote for {finding['criterion_id']} must be verbatim from the CV")


def test_a_cv_without_the_evidence_is_not_scored_anyway():
    """Ngược lại: không được 'chấm bừa' chỉ để giảm tải cho HR."""
    thin = "TRAN THI BINH\nKe toan tong hop\n\nKỸ NĂNG\nExcel, báo cáo thuế.\n"
    result = _engine().evaluate_criteria(thin, CRITERIA, None)
    assert result["findings"] == []
    assert set(result["unresolved_criterion_ids"]) == {c["criterion_id"] for c in CRITERIA}


def test_a_criterion_name_is_split_into_concepts_not_grepped_whole():
    assert _concept_variants("sql relational databases") == [
        "sql relational databases", "sql relational", "sql"]
    # "CI/CD" giữ nguyên: nó là một thuật ngữ, không phải phép chia.
    assert _concept_variants("ci cd pipelines") == ["ci cd pipelines", "ci cd"]
    # Từ đơn không phải thuật ngữ không bao giờ được tự đứng một mình.
    assert "programming" not in _concept_variants("python programming")


def test_a_products_name_stands_for_its_family_but_not_the_reverse():
    """PostgreSQL chứng minh SQL; SQL không chứng minh PostgreSQL."""
    engine = _engine()
    sql_spec = engine.build_requirement_spec(
        {"criterion_id": "x", "name": "SQL and Relational Databases", "category": "MUST_HAVE"})
    sql_variants = {variant for term in sql_spec.terms for variant in term.variants}
    assert "postgresql" in sql_variants

    pg_spec = engine.build_requirement_spec(
        {"criterion_id": "y", "name": "PostgreSQL", "category": "MUST_HAVE"})
    pg_variants = {variant for term in pg_spec.terms for variant in term.variants}
    assert "sql" not in pg_variants, "tiêu chí PostgreSQL không được coi 'SQL' là đủ"


def test_plural_and_singular_meet_each_other():
    """CV viết 'REST APIs', tiêu chí viết 'REST API'."""
    assert DeterministicMatchingEngine._singular_words("rest apis") == "rest api"
    assert DeterministicMatchingEngine._singular_words("automated testing") == "automated testing"
    # Những đuôi không phải số nhiều phải giữ nguyên.
    assert DeterministicMatchingEngine._singular_words("process class status") == "process class status"


def test_descriptions_reach_the_model():
    """B1: mô tả của tiêu chí là chỗ HR viết 'cần tìm gì'."""
    rubric = [{
        "criterion_id": "c0", "name": "Automated Testing", "category": "MUST_HAVE",
        "weight_in_group": 50,
        "description": "Ứng viên cần chứng minh đã viết unit test và integration test, không chỉ nêu tên công cụ.",
        "expected_evidence_keywords": ["pytest"],
    }]
    sent = LLMClient._safe_rubric(rubric)[0]
    assert "description" in sent, "mô tả bị bỏ khỏi payload chính là lỗi làm mô hình trả UNCLEAR"
    assert "unit test" in sent["description"]


def test_a_very_long_description_is_truncated():
    rubric = [{"criterion_id": "c0", "name": "X", "category": "MUST_HAVE",
               "weight_in_group": 100, "description": "a" * 5000}]
    assert len(LLMClient._safe_rubric(rubric)[0]["description"]) == 600


def test_a_criterion_without_a_description_adds_no_empty_key():
    rubric = [{"criterion_id": "c0", "name": "X", "category": "MUST_HAVE", "weight_in_group": 100}]
    assert "description" not in LLMClient._safe_rubric(rubric)[0]


def test_the_system_prompt_tells_the_model_what_a_description_is():
    """Không có câu này, mô hình có thể coi mô tả là danh sách bằng chứng bắt buộc."""
    source = Path(__file__).resolve().parents[1].joinpath(
        "app/services/llm_client.py").read_text(encoding="utf-8")
    assert "Treat it as the hiring team's" in source
    assert "never invent evidence" in source
