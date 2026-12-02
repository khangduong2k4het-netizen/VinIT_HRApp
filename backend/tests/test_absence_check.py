"""Vắng mặt khỏi CV là NO_MATCH, không phải "cần HR xác minh".

Bối cảnh: đo trên 3 CV thật mới nhất, 15/21 tiêu chí ra UNCLEAR và 11 trong số
đó có lý do "CV không nhắc tới". Mỗi tiêu chí thành một dòng "Cần HR xác minh".
Các test dưới đây khoá lại ranh giới của quy tắc mới, đặc biệt là **những ca
KHÔNG được đổi** — đó mới là phần dễ hỏng.
"""
from __future__ import annotations

from app.services.absence_check import absent_criteria, apply_absence_rule


def _spec(kind="SKILL", *variants):
    return {"kind": kind, "terms": [{"label": "t", "variants": list(variants)}]}


def _finding(outcome="UNCLEAR", band="HIGH", strength=0.9, cid="c1"):
    return {
        "criterion_id": cid, "outcome": outcome, "confidence_band": band,
        "evidence_strength": strength, "reasoning": "No evidence in the CV mentions Docker.",
        "requires_verification": True,
    }


CV = (
    "Nguyen Van A. Backend engineer, 5 years Python and Django. "
    "Built REST APIs, wrote pytest suites, reviewed SQL queries. "
    "Worked on payment systems and data pipelines for a retail platform."
)

#: CV thật của ca 2026-12-02: bằng chứng kiểm thử có, nhưng viết bằng "JUnit" —
#: một từ KHÔNG nằm trong `terms` của tiêu chí Testing. Dùng để phân biệt "từ
#: khoá rubric không khớp" với "bằng chứng không có".
CV_JUNIT = (
    "Andrei Popescu. Java backend engineer. "
    "Wrote JUnit tests for the business layer, raising module coverage from 30% to 65%. "
    "Produced revenue and stock reports for 32 stores using SQL and Power BI."
)


def test_absence_turns_unclear_into_no_match():
    """Docker không xuất hiện ở đâu trong CV -> NO_MATCH, không còn việc cho HR."""
    specs = {"c1": _spec("SKILL", "Docker", "container")}
    findings = [_finding()]
    updated, changed = apply_absence_rule(findings, specs, CV)
    assert updated[0]["outcome"] == "NO_MATCH"
    assert updated[0]["requires_verification"] is False
    assert updated[0]["score"] == 0.0
    assert changed and changed[0]["reason"] == "ABSENT_FROM_CV"


def test_presence_in_cv_keeps_unclear_for_hr():
    """Bằng chứng CÓ trong CV (dù model không thấy) -> vẫn để HR, KHÔNG tự đổi."""
    specs = {"c1": _spec("SKILL", "Python", "python3")}
    findings = [_finding()]
    updated, changed = apply_absence_rule(findings, specs, CV)
    assert updated[0]["outcome"] == "UNCLEAR"
    assert changed == []


def test_model_doubting_itself_keeps_unclear():
    """Band LOW và strength thấp = model tự nói không chắc -> không được tự quyết."""
    specs = {"c1": _spec("SKILL", "Docker")}
    findings = [_finding(band="LOW", strength=0.5)]
    updated, changed = apply_absence_rule(findings, specs, CV)
    assert updated[0]["outcome"] == "UNCLEAR"
    assert changed == []


def test_unreadable_cv_never_gets_absence_verdict():
    """CV không đọc được thì "không thấy" vô nghĩa -> giữ nguyên cho HR."""
    specs = {"c1": _spec("SKILL", "Docker")}
    findings = [_finding()]
    updated, changed = apply_absence_rule(findings, specs, "x")
    assert updated[0]["outcome"] == "UNCLEAR"
    assert changed == []


def test_years_degree_language_are_not_decidable_by_absence():
    """Ba loại này có logic riêng; 'không thấy từ khoá' không suy ra 'không đáp ứng'."""
    for kind in ("YEARS", "DEGREE", "LANGUAGE"):
        specs = {"c1": _spec(kind, "Kubernetes")}
        updated, changed = apply_absence_rule([_finding()], specs, CV)
        assert updated[0]["outcome"] == "UNCLEAR", kind
        assert changed == [], kind


def test_matched_criteria_are_untouched():
    """Chỉ đụng UNCLEAR; MATCH/NO_MATCH giữ nguyên."""
    specs = {"c1": _spec("SKILL", "Docker")}
    for outcome in ("MATCH", "STRONG_MATCH", "NO_MATCH"):
        updated, changed = apply_absence_rule([_finding(outcome=outcome)], specs, CV)
        assert updated[0]["outcome"] == outcome
        assert changed == []


def test_missing_spec_keeps_unclear():
    """Không có spec để kiểm chứng thì không được tự kết luận."""
    updated, changed = apply_absence_rule([_finding()], None, CV)
    assert updated[0]["outcome"] == "UNCLEAR"
    assert changed == []


def test_spec_without_variants_keeps_unclear():
    updated, changed = apply_absence_rule([_finding()], {"c1": {"kind": "SKILL", "terms": []}}, CV)
    assert updated[0]["outcome"] == "UNCLEAR"
    assert changed == []


def test_absence_note_is_recorded_in_reasoning():
    """Mỗi lần máy đổi kết luận của model phải để lại dấu vết đọc được."""
    specs = {"c1": _spec("SKILL", "Docker")}
    updated, _ = apply_absence_rule([_finding()], specs, CV)
    assert "Vắng mặt" in updated[0]["reasoning"]
    assert updated[0]["absence_override"]["checked_variants"] == ["docker"]


def test_vietnamese_accent_insensitive_matching():
    """CV tiếng Việt không dấu vẫn phải khớp được từ khoá có dấu."""
    specs = {"c1": _spec("SKILL", "Kiểm thử tự động")}
    cv = "Toi da lam kiem thu tu dong cho du an ngan hang."
    updated, changed = apply_absence_rule([_finding()], specs, cv)
    assert updated[0]["outcome"] == "UNCLEAR", "có bằng chứng thì không được đổi"
    assert changed == []


def test_absent_criteria_returns_only_decidable_ids():
    specs = {
        "c1": _spec("SKILL", "Docker"),          # vắng -> quyết được
        "c2": _spec("SKILL", "Python"),          # có -> giữ
        "c3": _spec("YEARS", "Kubernetes"),      # loại không quyết được
    }
    findings = [_finding(cid="c1"), _finding(cid="c2"), _finding(cid="c3")]
    decided = absent_criteria(findings, specs, CV)
    assert set(decided) == {"c1"}


def test_requirement_spec_in_database_format_is_understood():
    """`requirement_spec` đọc từ DB có `terms` là list CHUỖI, không phải dict.

    Đây là dạng thật trong production, và là dạng đã làm module này bỏ sót toàn
    bộ: test dựng tay bằng `{"label", "variants"}` vẫn xanh trong khi chạy thật
    thì không kích hoạt. Giữ cả hai dạng để không tái diễn.
    """
    db_spec = {"kind": "SKILL", "terms": ["Docker", "container", "Dockerfile"]}
    updated, changed = apply_absence_rule([_finding()], {"c1": db_spec}, CV)
    assert updated[0]["outcome"] == "NO_MATCH"
    assert changed and changed[0]["checked_variants"] == ["docker", "container", "dockerfile"]


def test_database_format_still_respects_presence():
    """Cùng dạng DB, nhưng CV có từ khoá -> phải giữ UNCLEAR (không đổi nhầm)."""
    db_spec = {"kind": "SKILL", "terms": ["Python", "FastAPI"]}
    updated, changed = apply_absence_rule([_finding()], {"c1": db_spec}, CV)
    assert updated[0]["outcome"] == "UNCLEAR"
    assert changed == []


def test_mixed_term_shapes_are_both_read():
    """Trộn hai dạng trong cùng một spec không được làm hỏng việc dò."""
    mixed = {"kind": "SKILL", "terms": [{"label": "t", "variants": ["Docker"]}, "container"]}
    updated, changed = apply_absence_rule([_finding()], {"c1": mixed}, CV)
    assert updated[0]["outcome"] == "NO_MATCH"
    assert changed[0]["checked_variants"] == ["docker", "container"]


def test_medium_band_with_high_strength_is_not_enough():
    """Phải chắc CẢ band HIGH và strength >= 0.8, không phải một trong hai.

    Ca thật: SQL của andrei có band=MEDIUM, strength=0.8, và reasoning ghi rõ
    "evidence shows hands-on SQL work". Cổng OR để lọt; cổng AND chặn.
    """
    specs = {"c1": _spec("SKILL", "Docker")}
    updated, changed = apply_absence_rule([_finding(band="MEDIUM", strength=0.8)], specs, CV)
    assert updated[0]["outcome"] == "UNCLEAR"
    assert changed == []


def test_high_band_with_low_strength_is_not_enough():
    specs = {"c1": _spec("SKILL", "Docker")}
    updated, changed = apply_absence_rule([_finding(band="HIGH", strength=0.5)], specs, CV)
    assert updated[0]["outcome"] == "UNCLEAR"
    assert changed == []


def test_criterion_hr_already_resolved_is_not_overridden():
    """HR đã kết luận "chưa rõ" thì máy KHÔNG được đổi thành NO_MATCH.

    Quyết định của người luôn thắng máy. Worker gọi `apply_absence_rule` SAU
    `apply_hr_verdicts`; nếu không loại trừ `human_resolved` thì một tiêu chí
    HR vừa bỏ công xác minh sẽ bị máy ghi đè thành "không đáp ứng" ở lần chấm
    sau — đúng loại lỗi làm HR mất niềm tin vào công cụ.
    """
    specs = {"c1": _spec("SKILL", "Docker")}
    findings = [_finding()]
    updated, _changed = apply_absence_rule(
        findings, specs, CV, human_resolved={"c1"})
    assert updated[0]["outcome"] == "UNCLEAR"


def test_human_resolved_does_not_block_other_criteria():
    """Loại trừ theo đúng tiêu chí, không phải tắt cả quy tắc."""
    specs = {"c1": _spec("SKILL", "Docker"), "c2": _spec("SKILL", "Kubernetes")}
    findings = [_finding(cid="c1"), _finding(cid="c2")]
    updated, changed = apply_absence_rule(findings, specs, CV, human_resolved={"c1"})
    assert [c["criterion_id"] for c in changed] == ["c2"]
    outcomes = {f["criterion_id"]: f["outcome"] for f in updated}
    assert outcomes["c1"] == "UNCLEAR", "HR đã quyết -> giữ"
    assert outcomes["c2"] == "NO_MATCH", "HR chưa quyết -> áp quy tắc"


# ---------------------------------------------------------------------------
# Lý do nói ngược lại kết luận
#
# Đo trên production (2026-12-01, hồ sơ Andrei Popescu, chấm bằng route dự phòng
# `deepseek-v4.1-flash:free` sau 9 lần 402):
#
#   SQL     → reasoning: "The CV explicitly shows SQL work and relational
#             database expertise" ... outcome = UNCLEAR
#   Testing → reasoning: "Unit testing is explicitly evidenced" ... outcome = UNCLEAR
#
# UNCLEAR bị loại khỏi cả tử số lẫn mẫu số, nên một tiêu chí thật ra ĐẠT lại làm
# điểm và độ phủ cùng tụt (coverage 0.89 → 0.30 trên cùng CV).
# ---------------------------------------------------------------------------
def _contradicting(cid="c1", reasoning="The CV explicitly shows Python work.", quote=""):
    return {
        "criterion_id": cid, "outcome": "UNCLEAR", "confidence_band": "HIGH",
        "confidence": 0.9, "score": None, "reasoning": reasoning,
        "evidence": {"verbatim_quote": quote, "page_number": None},
        "requires_verification": True,
    }


def test_reasoning_that_claims_evidence_is_flagged_not_silently_scored():
    """Không tự cho điểm — chỉ gắn cờ để tiêu chí được chấm lại.

    Máy không có trích dẫn nguyên văn để biện hộ cho một kết luận "đạt", và tự
    sinh trích dẫn là đúng thứ mà `evidence_items` sinh ra để chặn.
    """
    specs = {"c1": _spec("SKILL", "Python")}
    updated, changed = apply_absence_rule([_contradicting()], specs, CV)

    assert updated[0]["outcome"] == "UNCLEAR", "không tự nâng thành MATCH"
    assert updated[0]["score"] is None, "không cấp điểm chưa chứng minh được"
    assert updated[0]["requires_retry"] is True, "phải được chấm lại"
    assert updated[0]["contradictory_reasoning"]["reason"] == "REASONING_CONTRADICTS_UNCLEAR"
    assert changed and changed[0]["criterion_id"] == "c1"


def test_claim_of_evidence_without_the_keyword_in_cv_is_not_flagged():
    """Lời mô hình tự nó không đủ để sửa lời mô hình.

    Nếu từ khoá KHÔNG có trong CV thì câu "explicitly shows" là bịa, và UNCLEAR
    mới là kết luận an toàn — không đánh dấu, không chấm lại.
    """
    specs = {"c1": _spec("SKILL", "Kubernetes")}
    updated, changed = apply_absence_rule([_contradicting()], specs, CV)
    assert "requires_retry" not in updated[0]
    # Không có từ khoá → rơi vào luật vắng mặt: NO_MATCH, không phải chấm lại.
    assert updated[0]["outcome"] == "NO_MATCH"


def test_negated_reasoning_is_never_treated_as_evidence_present():
    """"no evidence that the CV explicitly shows X" chứa cả hai loại cụm từ."""
    from app.services.absence_check import reasoning_claims_evidence_present

    assert reasoning_claims_evidence_present("The CV explicitly shows SQL work.")
    assert not reasoning_claims_evidence_present(
        "There is no evidence that the CV explicitly shows SQL work.")
    assert not reasoning_claims_evidence_present("No mention of Docker is found.")
    assert not reasoning_claims_evidence_present("")


def test_a_human_verdict_is_never_flagged_for_retry():
    """Người đã kết luận thì máy không được xếp lại việc."""
    specs = {"c1": _spec("SKILL", "Python")}
    updated, changed = apply_absence_rule(
        [_contradicting()], specs, CV, human_resolved={"c1"})
    assert "requires_retry" not in updated[0]
    assert changed == []


def test_model_doubting_itself_is_not_flagged():
    """Lý do nói "không chắc" thì không phải mâu thuẫn — không chấm lại vô ích."""
    specs = {"c1": _spec("SKILL", "Python")}
    finding = _contradicting(reasoning="Evidence is ambiguous and unclear.")
    updated, _ = apply_absence_rule([finding], specs, CV)
    assert "requires_retry" not in updated[0]


def test_a_verified_quote_confirms_evidence_even_when_no_keyword_matches():
    """Ca thật 2026-12-02 (hồ sơ Andrei): từ khoá rubric KHÔNG khớp nhưng bằng chứng CÓ.

    Tiêu chí Testing có terms ["unit test","integration test","pytest","code review",
    "collaboration"], còn CV ghi "Wrote JUnit tests ... raising module coverage from
    30% to 65%". Không từ khoá nào khớp, nên tiêu chí rơi vào hàng đợi HR — trong
    khi chính mô hình đã trích đúng câu đó.

    Từ khoá rubric chỉ là MỘT cách chứng minh; trích dẫn của mô hình đã được đối
    chiếu với toàn văn CV là cách thứ hai, và nó cũng là phép đo chứ không phải
    niềm tin.
    """
    specs = {"c1": _spec("SKILL", "unit test", "integration test", "pytest")}
    finding = _contradicting(
        reasoning="Unit testing is explicitly evidenced (JUnit tests with a stated coverage improvement).",
        quote="Wrote JUnit tests for the business layer, raising module coverage from 30% to 65%",
    )
    updated, changed = apply_absence_rule([finding], specs, CV_JUNIT)
    assert updated[0]["requires_retry"] is True, "phải được chấm lại thay vì đẩy sang HR"
    assert changed and changed[0]["criterion_id"] == "c1"


def test_a_quote_that_is_not_in_the_cv_does_not_count_as_evidence():
    """Ngược lại: trích dẫn KHÔNG có trong CV thì không chứng minh được gì.

    Không có bước này thì mở đường cho mô hình tự "cứu" mình bằng cách bịa một
    câu rồi trích lại chính câu đó. Trích bịa + không từ khoá nào khớp = vắng
    mặt thật, nên kết luận vẫn là NO_MATCH (không phải "chấm lại").
    """
    specs = {"c1": _spec("SKILL", "unit test", "pytest")}
    finding = _contradicting(
        reasoning="Unit testing is explicitly evidenced.",
        quote="Wrote 500 pytest suites covering the entire platform",
    )
    updated, changed = apply_absence_rule([finding], specs, CV_JUNIT)
    assert updated[0].get("requires_retry") is not True, "trích bịa không được kích hoạt chấm lại"
    assert changed and changed[0]["reason"] == "ABSENT_FROM_CV"


def test_a_verified_quote_stops_the_candidate_from_being_failed():
    """Lỗi nặng nhất mà thay đổi này sửa: từ khoá rubric hẹp làm TRƯỢT oan.

    Trước đây "không từ khoá nào khớp" là đủ để máy đánh NO_MATCH. Với ca
    JUnit, CV có bằng chứng kiểm thử rõ ràng và mô hình đã trích đúng câu đó,
    nhưng từ khoá rubric không có chữ "JUnit" — nên ứng viên bị đánh trượt bởi
    chính sự hẹp của danh sách từ khoá, chứ không phải bởi thiếu kinh nghiệm.
    """
    specs = {"c1": _spec("SKILL", "unit test", "pytest")}
    finding = _contradicting(
        reasoning="Unit testing is explicitly evidenced (JUnit tests).",
        quote="Wrote JUnit tests for the business layer, raising module coverage from 30% to 65%",
    )
    updated, changed = apply_absence_rule([finding], specs, CV_JUNIT)
    assert all(item.get("reason") != "ABSENT_FROM_CV" for item in changed)
    assert updated[0]["outcome"] == "UNCLEAR", "không tự nâng thành MATCH, để HR đọc"


def test_absent_reasoning_still_wins_over_a_matching_quote():
    """Lý do nói rõ là THIẾU thì không được "cứu", kể cả khi có trích dẫn khớp.

    Đây là bất biến của `reasoning_claims_evidence_present`: thà bỏ sót một ca
    còn hơn kéo một tiêu chí mà mô hình đã nói rõ là thiếu.
    """
    specs = {"c1": _spec("SKILL", "unit test", "pytest")}
    finding = _contradicting(
        reasoning="There is no evidence of unit testing or collaboration in the CV.",
        quote="Wrote JUnit tests for the business layer, raising module coverage from 30% to 65%",
    )
    updated, changed = apply_absence_rule([finding], specs, CV_JUNIT)
    assert updated[0].get("requires_retry") is not True
    assert not changed
