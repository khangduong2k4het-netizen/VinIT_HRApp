"""Luật chọn mẫu hiệu chuẩn.

Hàng đợi này là chỗ một lỗi hệ thống được phát hiện trước khi nó lặp lại trên
mọi hồ sơ tương tự. Nếu nó chọn mẫu sai — chỉ những hồ sơ đã được xem, hoặc
những hồ sơ chưa có điểm — thì nó trông như đang hoạt động mà không kiểm gì cả.
"""
from app.services.calibration_queue import (
    calibration_reason,
    calibration_risk,
    fully_reviewed_application_ids,
    select_calibration_sample,
)


def item(application_id="a1", score=90.0, coverage=1.0, needs_verification=False,
         source="RULE", matching_status="MEETS_MANDATORY"):
    """Một dòng xếp hạng, đúng hình dạng mà `/ranking/latest` trả về."""
    return {
        "application_id": application_id,
        "matching_score": score,
        "evidence_coverage": coverage,
        "needs_verification": needs_verification,
        "decision_source": source,
        "matching_status": matching_status,
    }


def test_a_confident_but_thin_verdict_is_the_riskiest_case():
    thin = calibration_risk(item(score=95.0, coverage=0.72))
    solid = calibration_risk(item(score=95.0, coverage=1.0))
    assert thin > solid, "điểm cao với bằng chứng mỏng nguy hiểm hơn điểm cao có bằng chứng đủ"


def test_model_decisions_carry_more_risk_than_rule_decisions():
    """Cùng CV, hai lần chạy cùng một mô hình có thể ra hai kết quả; rule thì không."""
    assert calibration_risk(item(source="LLM")) > calibration_risk(item(source="RULE"))


def test_a_very_low_score_is_also_worth_checking():
    """Một lần loại oan khó phát hiện hơn một lần xếp hạng thấp."""
    assert calibration_risk(item(score=10.0, coverage=1.0)) > 0


def test_items_already_in_the_verification_queue_are_not_duplicated():
    rows = select_calibration_sample([
        item("flagged", score=99.0, needs_verification=True),
        item("clean", score=85.0),
    ])
    assert [row["application_id"] for row in rows] == ["clean"]


def test_items_a_person_already_decided_are_skipped():
    rows = select_calibration_sample(
        [item("a1"), item("a2")],
        skip_ids={"a1"},
    )
    assert [row["application_id"] for row in rows] == ["a2"]


def test_unscored_applications_are_left_to_the_scoring_queue():
    rows = select_calibration_sample([item("a1", score=None, matching_status="NOT_ASSESSED")])
    assert rows == []


def test_an_unreadable_cv_is_not_a_calibration_sample():
    """CV hỏng không phải ca để đánh giá chất lượng chấm — chưa chấm được gì."""
    rows = select_calibration_sample([item("a1", matching_status="CV_UNREADABLE")])
    assert rows == []


def test_the_sample_is_ordered_by_risk_not_by_input_order():
    rows = select_calibration_sample([
        item("safe", score=95.0, coverage=1.0),
        item("risky", score=95.0, coverage=0.72),
    ])
    assert [row["application_id"] for row in rows] == ["risky", "safe"]


def test_the_limit_is_respected():
    rows = select_calibration_sample([item(f"a{i}") for i in range(30)], limit=5)
    assert len(rows) == 5


def test_every_row_explains_why_it_is_there():
    """Không có lý do thì danh sách trông ngẫu nhiên và HR bỏ qua nó."""
    rows = select_calibration_sample([
        item("a1", score=95.0, coverage=0.72),
        item("a2", score=95.0, coverage=1.0),
        item("a3", score=10.0),
    ])
    for row in rows:
        assert row["calibration_reason"]
        assert row["calibration_reason"] != calibration_reason({}), "lý do phải cụ thể cho hồ sơ đó"


def test_the_reason_names_the_actual_problem():
    assert "chưa đối chiếu hết" in calibration_reason(item(score=95.0, coverage=0.72))
    assert "loại oan" in calibration_reason(item(score=10.0, coverage=1.0))
    assert "đầu danh sách" in calibration_reason(item(score=95.0, coverage=1.0))


def test_input_rows_are_not_mutated():
    original = item("a1")
    snapshot = dict(original)
    select_calibration_sample([original])
    assert original == snapshot, "thêm trường vào bản gốc sẽ rò rỉ sang nơi khác dùng cùng dữ liệu"


def test_one_verdict_does_not_take_the_whole_application_out():
    """HR sửa 1 trong 12 tiêu chí ⇒ hồ sơ vẫn phải ở lại hàng đợi.

    Đây là chỗ công của HR bị tính ngược: quyết một tiêu chí làm cả hồ sơ biến
    mất, nên 11 tiêu chí còn lại không bao giờ được ai nhìn lại — dù đó chính
    là những chỗ máy có thể đã sai.
    """
    skips = fully_reviewed_application_ids({"a1": 1}, {"a1": 12})
    assert skips == set()


def test_an_application_is_skipped_only_when_every_criterion_is_decided():
    assert fully_reviewed_application_ids({"a1": 12}, {"a1": 12}) == {"a1"}


def test_an_unscored_application_is_never_considered_reviewed():
    """Không biết có bao nhiêu tiêu chí thì không thể nói đã quyết hết."""
    assert fully_reviewed_application_ids({"a1": 3}, {}) == set()


def test_a_partially_decided_batch_skips_only_the_finished_ones():
    skips = fully_reviewed_application_ids({"a1": 5, "a2": 2}, {"a1": 5, "a2": 5})
    assert skips == {"a1"}, "chỉ hồ sơ đã quyết hết mới rời hàng đợi"
