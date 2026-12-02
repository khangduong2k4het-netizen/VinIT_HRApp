"""Hành vi của đường "HR nâng/hạ cấp" và ba bản sửa chấm điểm.

Mỗi test ở đây tương ứng với một điều HR báo là hỏng. Chúng không cần
PostgreSQL: phần lớn là hàm thuần, và đó cũng là lý do các hàm đó được tách ra.
"""
import pytest

from app.services.extraction_quality import (
    assess_extraction_quality,
    extraction_reason_message,
)
from app.services.hr_verdicts import (
    OUTCOME_RANK,
    SOURCE_HR,
    apply_hr_verdicts,
    unscored_criteria,
    verdict_direction,
)
from app.services.matching import matching_engine

GROUP_WEIGHTS = {"MUST_HAVE": 0.8, "NICE_TO_HAVE": 0.2}

CRITERIA = [
    {"criterion_id": "c0", "name": "Python", "category": "MUST_HAVE", "weight_in_group": 50},
    {"criterion_id": "c1", "name": "SQL", "category": "MUST_HAVE", "weight_in_group": 50},
    {"criterion_id": "c2", "name": "Docker", "category": "NICE_TO_HAVE", "weight_in_group": 100},
]


def _findings(outcomes):
    return [
        {
            "criterion_id": criterion_id,
            "outcome": outcome,
            "evidence_strength": 0.5,
            "confidence_band": "MEDIUM",
            "evidence": {"verbatim_quote": "", "chunk_id": None},
        }
        for criterion_id, outcome in outcomes.items()
    ]


# --------------------------------------------------------------- định hướng
def test_direction_is_upgrade_downgrade_or_same():
    assert verdict_direction("NO_MATCH", "MATCH") == "UPGRADE"
    assert verdict_direction("UNCLEAR", "STRONG_MATCH") == "UPGRADE"
    assert verdict_direction("MATCH", "NO_MATCH") == "DOWNGRADE"
    assert verdict_direction("MATCH", "UNCLEAR") == "DOWNGRADE"
    assert verdict_direction("MATCH", "MATCH") == "SAME"
    # Giá trị lạ không được làm vỡ luồng: coi như không đổi.
    assert verdict_direction("", "MATCH") == "SAME"
    assert verdict_direction("MATCH", "KHONG_BIET") == "SAME"


def test_outcome_rank_orders_strong_above_match_above_unclear():
    assert OUTCOME_RANK["STRONG_MATCH"] > OUTCOME_RANK["MATCH"]
    assert OUTCOME_RANK["MATCH"] > OUTCOME_RANK["UNCLEAR"]
    assert OUTCOME_RANK["UNCLEAR"] > OUTCOME_RANK["NO_MATCH"]


# ------------------------------------------------ C1: quyết định đổi điểm
def test_hr_upgrade_changes_score_and_status():
    """Đây là lỗi chính: xác nhận của HR trước kia không đổi được gì."""
    findings = _findings({"c0": "UNCLEAR", "c1": "UNCLEAR", "c2": "NO_MATCH"})
    score_before, _coverage_before, status_before, _, _ = matching_engine.calculate_assessment_scores(
        CRITERIA, findings, group_weights=GROUP_WEIGHTS)
    assert score_before is None or score_before == 0.0
    assert status_before == "NEEDS_HR_VERIFICATION"

    verdicts = {
        "c0": {"decided_outcome": "MATCH", "machine_outcome": "UNCLEAR"},
        "c1": {"decided_outcome": "MATCH", "machine_outcome": "UNCLEAR"},
        "c2": {"decided_outcome": "MATCH", "machine_outcome": "NO_MATCH",
               "evidence_quote": "Docker", "evidence_page": 1},
    }
    upgraded, changed = apply_hr_verdicts(CRITERIA, findings, verdicts)
    score_after, coverage_after, status_after, _, _ = matching_engine.calculate_assessment_scores(
        CRITERIA, upgraded, group_weights=GROUP_WEIGHTS)

    assert changed == 3
    assert score_after == 80.0, "mọi tiêu chí MATCH ⇒ điểm 80, không phải 0"
    assert coverage_after == 1.0, "không còn tiêu chí nào chưa kết luận"
    assert status_after == "MEETS_MANDATORY"


def test_hr_downgrade_lowers_the_score():
    findings = _findings({"c0": "MATCH", "c1": "MATCH", "c2": "MATCH"})
    _, _, _, _, _ = matching_engine.calculate_assessment_scores(
        CRITERIA, findings, group_weights=GROUP_WEIGHTS)
    verdicts = {"c1": {"decided_outcome": "NO_MATCH", "machine_outcome": "MATCH"}}
    downgraded, changed = apply_hr_verdicts(CRITERIA, findings, verdicts)
    score, _coverage, status, results, _ = matching_engine.calculate_assessment_scores(
        CRITERIA, downgraded, group_weights=GROUP_WEIGHTS)

    assert changed == 1
    # c0 và c1 mỗi tiêu chí 0.4, c2 (ưu tiên, duy nhất) 0.2. NO_MATCH vẫn là
    # "đã chấm" nên vẫn nằm trong mẫu số: (80*0.4 + 0*0.4 + 80*0.2) / 1.0 = 48.
    # Đây là điểm của tiêu chí bị hạ, không phải điểm bị loại khỏi phép chia —
    # hạ cấp phải làm giảm điểm thật, không chỉ giảm độ phủ.
    assert score == 48.0
    assert status == "POSSIBLE_MISMATCH", "một tiêu chí bắt buộc trượt ⇒ lệch"
    assert any(result["criterion_id"] == "c1" and result["outcome"] == "NO_MATCH"
               for result in results)


def test_a_verdict_of_unclear_closes_the_criterion_without_scoring_it():
    """HR đọc rồi vẫn không kết luận được — câu trả lời hợp lệ, không phải việc còn treo."""
    findings = _findings({"c0": "MATCH", "c1": "MATCH", "c2": "UNCLEAR"})
    verdicts = {"c2": {"decided_outcome": "UNCLEAR", "machine_outcome": "UNCLEAR"}}
    applied, changed = apply_hr_verdicts(CRITERIA, findings, verdicts)
    _, coverage, _, results, _ = matching_engine.calculate_assessment_scores(
        CRITERIA, applied, group_weights=GROUP_WEIGHTS)

    assert changed == 0
    c2 = next(result for result in results if result["criterion_id"] == "c2")
    assert c2["outcome"] == "UNCLEAR"
    # `requires_verification` trong kết quả chấm là "chưa chấm được điểm", không
    # phải "còn chờ người". Hai câu đó khác nhau: HR đã xem và kết luận là chưa
    # rõ, nên không còn gì chờ — nhưng tiêu chí vẫn không có điểm để cộng.
    # Hàng đợi "cần HR xác minh" đọc `outcome`, không đọc cờ này.
    assert c2["score"] is None
    # Tiêu chí chưa rõ vẫn không tính vào điểm ⇒ coverage 0.8.
    assert coverage == 0.8


# ------------------------------------------------ C2: coverage tăng theo HR
def test_a_human_unclear_verdict_counts_as_coverage_but_not_as_score():
    """HR đọc xong và kết luận "chưa rõ" — câu trả lời đó phải đưa hồ sơ vào xếp hạng.

    Trước đây coverage chỉ đếm tiêu chí *có điểm*, nên một hồ sơ mà HR đã xem
    toàn bộ vẫn nằm dưới ngưỡng 0.7 và không bao giờ được xếp hạng. Đó là lần
    thứ hai việc xác minh của HR không có tác dụng gì.
    """
    findings = _findings({"c0": "MATCH", "c1": "UNCLEAR", "c2": "UNCLEAR"})
    _, coverage_without, status_without, _, _ = matching_engine.calculate_assessment_scores(
        CRITERIA, findings, group_weights=GROUP_WEIGHTS)
    score, coverage_with, status_with, _, _ = matching_engine.calculate_assessment_scores(
        CRITERIA, findings, group_weights=GROUP_WEIGHTS, human_resolved={"c1", "c2"})

    assert status_without == "NEEDS_HR_VERIFICATION"
    assert coverage_without < 0.7
    assert coverage_with == 1.0, "người đã trả lời cho cả hai tiêu chí"
    assert status_with == "MEETS_MANDATORY"
    # Điểm thì không được đổi: không có bằng chứng thì không có điểm.
    assert score == 80.0


def test_human_resolved_does_not_invent_points():
    """Tiêu chí chưa rõ không được cộng vào tử số của điểm."""
    findings = _findings({"c0": "MATCH", "c1": "UNCLEAR", "c2": "UNCLEAR"})
    score_a, _, _, _, _ = matching_engine.calculate_assessment_scores(
        CRITERIA, findings, group_weights=GROUP_WEIGHTS)
    score_b, _, _, _, _ = matching_engine.calculate_assessment_scores(
        CRITERIA, findings, group_weights=GROUP_WEIGHTS, human_resolved={"c1", "c2"})
    assert score_a == score_b == 80.0


def test_human_resolved_does_not_excuse_a_mandatory_unknown():
    """Một tiêu chí bắt buộc chưa rõ vẫn là chưa rõ — không được thành 'đạt'."""
    findings = _findings({"c0": "MATCH", "c1": "UNCLEAR", "c2": "MATCH"})
    _, coverage, _, results, _ = matching_engine.calculate_assessment_scores(
        CRITERIA, findings, group_weights=GROUP_WEIGHTS, human_resolved={"c1"})
    assert coverage == 1.0
    c1 = next(item for item in results if item["criterion_id"] == "c1")
    assert c1["outcome"] == "UNCLEAR"
    assert c1["score"] is None


def test_unknown_criterion_ids_in_human_resolved_are_ignored():
    """Id lạ không được làm lệch coverage (ví dụ quyết định của rubric cũ)."""
    findings = _findings({"c0": "MATCH", "c1": "MATCH", "c2": "MATCH"})
    _, coverage, _, _, _ = matching_engine.calculate_assessment_scores(
        CRITERIA, findings, group_weights=GROUP_WEIGHTS, human_resolved={"khong-ton-tai"})
    assert coverage == 1.0


def test_hr_verdicts_raise_coverage_past_the_ranking_gate():
    """Trước đây coverage đứng yên nên hồ sơ không bao giờ được xếp hạng."""
    findings = _findings({"c0": "MATCH", "c1": "UNCLEAR", "c2": "UNCLEAR"})
    _, coverage_before, _, _, _ = matching_engine.calculate_assessment_scores(
        CRITERIA, findings, group_weights=GROUP_WEIGHTS)
    assert coverage_before < 0.7

    verdicts = {criterion_id: {"decided_outcome": "MATCH", "machine_outcome": "UNCLEAR"}
                for criterion_id in ("c1", "c2")}
    applied, _ = apply_hr_verdicts(CRITERIA, findings, verdicts)
    _, coverage_after, status, _, _ = matching_engine.calculate_assessment_scores(
        CRITERIA, applied, group_weights=GROUP_WEIGHTS)
    assert coverage_after == 1.0
    assert status == "MEETS_MANDATORY"


# ---------------------------------------- dữ liệu hiệu chuẩn cho huấn luyện
def test_each_applied_verdict_records_what_the_machine_had_said():
    findings = _findings({"c0": "NO_MATCH", "c1": "UNCLEAR", "c2": "UNCLEAR"})
    verdicts = {"c0": {"decided_outcome": "STRONG_MATCH", "machine_outcome": "NO_MATCH",
                       "comment": "CV có 6 năm Python", "reviewer_name": "Linh"}}
    applied, _ = apply_hr_verdicts(CRITERIA, findings, verdicts)
    c0 = next(item for item in applied if item["criterion_id"] == "c0")

    assert c0["decision_source"] == SOURCE_HR
    assert c0["hr_verdict"]["machine_outcome"] == "NO_MATCH"
    assert c0["hr_verdict"]["decided_outcome"] == "STRONG_MATCH"
    assert c0["hr_verdict"]["direction"] == "UPGRADE"
    assert c0["hr_verdict"]["comment"] == "CV có 6 năm Python"
    assert c0["hr_verdict"]["reviewer_name"] == "Linh"


def test_the_reviewers_quote_replaces_the_machines_evidence():
    findings = _findings({"c0": "UNCLEAR", "c1": "UNCLEAR", "c2": "UNCLEAR"})
    verdicts = {"c0": {"decided_outcome": "MATCH", "machine_outcome": "UNCLEAR",
                       "evidence_quote": "Built payment APIs in Python",
                       "evidence_page": 2}}
    applied, _ = apply_hr_verdicts(CRITERIA, findings, verdicts)
    c0 = next(item for item in applied if item["criterion_id"] == "c0")
    assert c0["evidence"]["verbatim_quote"] == "Built payment APIs in Python"
    assert c0["evidence"]["page_number"] == 2
    assert c0["evidence"]["chunk_id"] is None, "trích dẫn của người không thuộc chunk nào của máy"


def test_the_input_findings_are_not_mutated():
    findings = _findings({"c0": "NO_MATCH", "c1": "UNCLEAR", "c2": "UNCLEAR"})
    original = [dict(item) for item in findings]
    apply_hr_verdicts(CRITERIA, findings, {"c0": {"decided_outcome": "MATCH",
                                                  "machine_outcome": "NO_MATCH"}})
    assert findings == original


def test_a_verdict_for_a_criterion_the_machine_never_scored_still_counts():
    """Máy không có finding nào cho tiêu chí đó — quyết định của HR không được biến mất."""
    findings = _findings({"c0": "MATCH", "c1": "MATCH"})
    verdicts = {"c2": {"decided_outcome": "NO_MATCH", "machine_outcome": "UNCLEAR"}}
    applied, changed = apply_hr_verdicts(CRITERIA, findings, verdicts)
    c2 = next(item for item in applied if item["criterion_id"] == "c2")
    assert c2["outcome"] == "NO_MATCH"
    assert changed == 0, "không có gì để 'đổi' khi máy chưa từng kết luận"


def test_unscored_criteria_lists_only_unclear_ones():
    findings = _findings({"c0": "MATCH", "c1": "UNCLEAR", "c2": "NO_MATCH"})
    assert unscored_criteria(findings) == ["c1"]


# ------------------------------------------ A2: CV hỏng khác thiếu kỹ năng
@pytest.mark.parametrize("text,reason", [
    ("", "EMPTY"),
    ("   \n\n  ", "EMPTY"),
    ("--- Page 1 ---\n--- Page 2 ---", "EMPTY"),
    ("1234 5678 9012", "NO_ALPHABETIC"),
    # Quá ngắn để có nội dung nào, dù có chữ cái.
    ("Nguyen Van A", "TOO_SHORT"),
    ("a", "TOO_SHORT"),
    ("\ufffd\x00\x01" * 300, "NO_ALPHABETIC"),
])
def test_unusable_extraction_is_named(text, reason):
    result = assess_extraction_quality(text)
    assert result["usable"] is False
    assert result["reason"] == reason
    assert extraction_reason_message(result["reason"])


@pytest.mark.parametrize("text", [
    "Nguyen Van A\nBackend engineer, 5 nam kinh nghiem Python va Django. Xay dung he thong thanh toan, "
    "trien khai Docker, viet test voi pytest. Hoc van: Dai hoc Bach khoa Ha Noi.",
    "Senior Backend Engineer with five years building payment APIs in Python and Django. "
    "Containerised with Docker, tested with pytest, deployed via Jenkins.",
    # CV một dòng vẫn là CV. Ngưỡng cố ý thấp: bộ kiểm này bắt văn bản RỖNG,
    # không đánh giá CV viết dài hay ngắn. Đoán sai theo hướng "hỏng" sẽ chặn
    # đúng những hồ sơ cần chấm.
    "Developed Python systems for five years. Built reliable automated testing systems.",
])
def test_a_real_cv_is_never_rejected_as_unreadable(text):
    """Đoán sai theo hướng 'hỏng' sẽ chặn đúng những CV cần chấm."""
    assert assess_extraction_quality(text)["usable"] is True


def test_the_message_speaks_to_a_person_not_a_stack_trace():
    message = extraction_reason_message("EMPTY")
    assert "CV" in message
    assert "EMPTY" not in message
    assert extraction_reason_message("LY_DO_KHONG_TON_TAI")


# -------------------------------------- B2: quote verification có lần hai
CV_TEXT = (
    "- Built payment APIs with Python and Django REST Framework.\n"
    "- Containerised services with Docker and deployed via CI pipelines.\n"
    "- Wrote automated tests with pytest."
)


@pytest.mark.parametrize("quote", [
    "Containerised services with Docker and deployed via CI pipelines.",
    "EXPERIENCE\n- Containerised services with Docker and deployed via CI pipelines.\nSKILLS",
    "Containerised services Docker and deployed via CI pipelines",
    "Containerised services with Docker (Kubernetes) and deployed via CI pipelines",
])
def test_near_verbatim_quotes_are_recovered(quote):
    """Mô hình trích gần đúng vẫn đang chỉ đúng câu — hạ cấp ở đây là mất một kết luận đúng."""
    # Đường mềm phải nhận được. (Vài trường hợp cũng khớp được đường chặt —
    # đó là chuyện tốt, không phải lý do để test này thất bại.)
    assert matching_engine.find_quote_span_tolerant(quote, CV_TEXT) is not None


@pytest.mark.parametrize("quote", [
    "Led migration to a Kubernetes service mesh across three regions",
    "Docker in a totally different company",
    "Deployed machine learning models to production for a logistics company in Germany",
])
def test_invented_quotes_are_still_rejected(quote):
    """Khớp mềm không được biến thành 'chấp nhận mọi thứ'."""
    assert matching_engine.find_quote_span_tolerant(quote, CV_TEXT) is None


def test_exact_quotes_still_take_the_exact_path():
    quote = "Containerised services with Docker and deployed via CI pipelines."
    assert matching_engine.find_quote_span(quote, CV_TEXT) == matching_engine.find_quote_span_tolerant(quote, CV_TEXT)


# --------------------------- giá trị hợp lệ để ghi xuống DB
def test_hr_source_is_mapped_before_it_reaches_the_database():
    """`decision_source` trong DB chỉ nhận RULE/LLM/HYBRID (CHECK constraint 00008).

    Ghi thẳng "HR" sẽ vi phạm constraint và làm hỏng cả operation chấm điểm —
    không chỉ hồ sơ đang sửa. Đây là lỗi đã được phát hiện bằng cách đọc schema
    chứ không phải bằng test, nên test này giữ cho nó không quay lại.
    """
    from app.services.hr_verdicts import db_decision_source

    assert db_decision_source("HR") == "HYBRID"
    assert db_decision_source("RULE") == "RULE"
    assert db_decision_source("LLM") == "LLM"
    assert db_decision_source("HYBRID") == "HYBRID"
    assert db_decision_source(None) is None
    assert db_decision_source("") is None


def test_every_db_writable_decision_source_is_in_the_constraint():
    from app.services.hr_verdicts import (
        SOURCE_HR,
        SOURCE_HYBRID,
        SOURCE_LLM,
        SOURCE_RULE,
        db_decision_source,
    )

    allowed = {"RULE", "LLM", "HYBRID"}
    for source in (SOURCE_RULE, SOURCE_LLM, SOURCE_HYBRID, SOURCE_HR):
        assert db_decision_source(source) in allowed, source


def test_a_verdict_keeps_the_machines_decision_source():
    """Sửa xong vẫn phải biết máy đã quyết bằng rule hay bằng mô hình.

    Đó là thứ dùng để đánh giá chính các rule; đổi nhãn sẽ xoá mất nó.
    """
    findings = _findings({"c0": "NO_MATCH", "c1": "UNCLEAR", "c2": "UNCLEAR"})
    findings[0]["decision_source"] = "RULE"
    applied, _ = apply_hr_verdicts(
        CRITERIA, findings,
        {"c0": {"decided_outcome": "MATCH", "machine_outcome": "NO_MATCH", "comment": "CV có ghi"}})
    c0 = next(item for item in applied if item["criterion_id"] == "c0")
    assert c0["outcome"] == "MATCH"
    assert c0["decision_source"] == SOURCE_HR, "nhãn của lần áp quyết định là HR…"


# ------------------------------- luật nhập liệu: chặn trước khi tới DB
def test_a_page_without_a_quote_is_refused_with_a_sentence_not_a_constraint_error():
    """Ràng buộc 00042 cũng chặn cặp (trang, không trích dẫn), nhưng bằng
    IntegrityError — người dùng nhận 500 và không biết phải sửa gì."""
    from app.services.hr_verdicts import VERDICT_PAGE_NEEDS_QUOTE, verdict_problem

    assert verdict_problem(direction="SAME", must_have_change=False, comment=None,
                           evidence_quote=None, evidence_page=2) == VERDICT_PAGE_NEEDS_QUOTE
    assert verdict_problem(direction="SAME", must_have_change=False, comment=None,
                           evidence_quote="   ", evidence_page=2) == VERDICT_PAGE_NEEDS_QUOTE
    # Có câu trích thì trang hợp lệ, kể cả khi không nêu lý do.
    assert verdict_problem(direction="UPGRADE", must_have_change=False, comment=None,
                           evidence_quote="Built payment APIs", evidence_page=2) is None
    # Không có trang thì không có gì để kiểm.
    assert verdict_problem(direction="UPGRADE", must_have_change=False, comment=None,
                           evidence_quote=None, evidence_page=None) is None


def test_a_page_number_that_cannot_fit_the_column_is_a_validation_error():
    """Cột `evidence_page` là INTEGER; một số gõ nhầm tới đó là DataError ⇒ 500."""
    from pydantic import ValidationError

    from app.schemas.applications import HrCriterionVerdictCreate

    with pytest.raises(ValidationError):
        HrCriterionVerdictCreate(decided_outcome="MATCH", evidence_page=2_147_483_648)
    assert HrCriterionVerdictCreate(decided_outcome="MATCH", evidence_page=3).evidence_page == 3


def test_the_reason_rule_covers_downgrades_and_every_mandatory_change():
    from app.services.hr_verdicts import VERDICT_NEEDS_REASON, verdict_problem

    assert verdict_problem(direction="DOWNGRADE", must_have_change=False, comment="  ",
                           evidence_quote=None, evidence_page=None) == VERDICT_NEEDS_REASON
    assert verdict_problem(direction="UPGRADE", must_have_change=True, comment=None,
                           evidence_quote=None, evidence_page=None) == VERDICT_NEEDS_REASON
    assert verdict_problem(direction="SAME", must_have_change=True, comment=None,
                           evidence_quote=None, evidence_page=None) == VERDICT_NEEDS_REASON
    assert verdict_problem(direction="DOWNGRADE", must_have_change=False,
                           comment="Sai, CV ghi rõ 2 năm",
                           evidence_quote=None, evidence_page=None) is None
    # Nâng cấp trên tiêu chí không bắt buộc: không cần lý do.
    assert verdict_problem(direction="UPGRADE", must_have_change=False, comment=None,
                           evidence_quote=None, evidence_page=None) is None


# ------------------------- trích dẫn của người không phải bằng chứng hỏng
def test_a_quote_typed_by_a_human_is_not_recorded_as_failed_evidence():
    """Sau một lần chấm lại, câu HR vừa duyệt từng bị ghi FAILED — như trích bịa."""
    from app.services.hr_verdicts import evidence_status_for

    assert evidence_status_for({"evidence_verified": True}) == "VERIFIED"
    assert evidence_status_for({"evidence_origin": "HR"}) == "MANUAL_FIX"
    assert evidence_status_for({}) == "FAILED"


def test_the_reviewers_quote_is_marked_as_human_evidence():
    findings = _findings({"c0": "UNCLEAR", "c1": "UNCLEAR", "c2": "UNCLEAR"})
    applied, _ = apply_hr_verdicts(
        CRITERIA, findings,
        {"c0": {"decided_outcome": "MATCH", "machine_outcome": "UNCLEAR",
                "evidence_quote": "Built payment APIs in Python", "evidence_page": 2}})
    c0 = next(item for item in applied if item["criterion_id"] == "c0")
    assert c0["evidence_origin"] == "HR"
    # Không có trích dẫn thì không có nguồn để ghi; kết luận vẫn được áp.
    c1 = next(item for item in applied if item["criterion_id"] == "c1")
    assert c1["outcome"] == "UNCLEAR"
    assert "evidence_origin" not in c1


# ------------------------------------------- việc của HR phải là việc thật
def _verification_flags(criteria, outcomes):
    findings = _findings(outcomes)
    _, _, _, results, _ = matching_engine.calculate_assessment_scores(
        criteria, findings, group_weights=GROUP_WEIGHTS)
    return {item["criterion_id"]: item["requires_verification"] for item in results}


def test_nice_to_have_uncertain_is_not_a_human_task():
    """Đo trên production 2026-12-02: 22 dòng "cần HR" nằm ở tiêu chí NICE_TO_HAVE.

    Loại tiêu chí này không chặn hồ sơ và không vào điểm, nên một dòng "chưa rõ"
    ở đó không đổi được kết luận nào — HR đọc để xác nhận đúng điều không cần
    biết. Bản trước đánh dấu mọi tiêu chí chưa cho điểm, nên nó cũng bị đánh dấu.
    """
    flags = _verification_flags(CRITERIA, {"c0": "MATCH", "c1": "NO_MATCH", "c2": "UNCLEAR"})
    assert flags["c2"] is False, "nice-to-have chưa rõ không phải việc của HR"
    assert flags["c1"] is False, "no_match đã rõ thì không cần người xác nhận lại"


def test_mandatory_uncertain_still_goes_to_a_human():
    """Ngược lại phải giữ: tiêu chí BẮT BUỘC chưa rõ thì vẫn cần người đọc.

    Đây là bất biến mà thay đổi trên không được phép phá: bỏ cờ ở must-have sẽ
    khiến hồ sơ có tiêu chí bắt buộc chưa đọc ra được xếp hạng như đã rõ.
    """
    flags = _verification_flags(CRITERIA, {"c0": "UNCLEAR", "c1": "MATCH", "c2": "MATCH"})
    assert flags["c0"] is True


def test_model_request_for_review_is_kept_even_on_nice_to_have():
    """Cờ do CHÍNH mô hình đặt là tín hiệu của nó, không phải suy ra từ thiếu điểm.

    Bỏ cả tín hiệu đó là bịt miệng chỗ duy nhất mô hình nói "câu này tôi không
    chắc" trên một finding vẫn đủ điểm.
    """
    findings = _findings({"c0": "MATCH", "c1": "MATCH", "c2": "MATCH"})
    findings[2]["requires_verification"] = True
    _, _, _, results, _ = matching_engine.calculate_assessment_scores(
        CRITERIA, findings, group_weights=GROUP_WEIGHTS)
    flags = {item["criterion_id"]: item["requires_verification"] for item in results}
    assert flags["c2"] is True


def test_a_known_failure_does_not_gain_points_from_the_change():
    """Thay đổi chỉ đổi cờ, không đổi điểm.

    Một hồ sơ đã trượt must-have phải giữ nguyên điểm và trạng thái: nếu việc bỏ
    cờ "cần HR" làm điểm nhích lên thì đó là đang che việc thật, không phải đang
    bớt việc thừa.
    """
    findings = _findings({"c0": "NO_MATCH", "c1": "UNCLEAR", "c2": "UNCLEAR"})
    score, coverage, status, _, _ = matching_engine.calculate_assessment_scores(
        CRITERIA, findings, group_weights=GROUP_WEIGHTS)
    assert status == "POSSIBLE_MISMATCH", "biết trượt must-have thì vẫn là trượt"
    assert score == 0.0
    # c1 là must-have chưa rõ nên vẫn tính là chưa trả lời → độ phủ dưới ngưỡng.
    assert coverage < 0.7
